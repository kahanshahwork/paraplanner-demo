"""
The model-routing seam. ONE calling interface for every model. The caller picks
a model_id (user-selected in the UI); the router looks up its provider, uses that
provider's single key + base_url, and speaks the OpenAI-compatible /chat/completions
protocol (both NVIDIA build and OpenAI expose this). Switching models is a config
entry in config.MODEL_REGISTRY — never a code change. The SAME router is reused by
extraction now and SoA later.

Every call returns the text AND a token record (in/out) so the UI can show
"in tokens / out tokens" for every extraction.
"""
from dataclasses import dataclass, field
from typing import Any, Optional
from app.services import net, pages
import datetime as _dt
import os

from app.core import settings as _settings
from app.core.settings import DATA_ROOT

from app.core.config import (MODEL_REGISTRY, PROVIDERS,
                             OPENROUTER_SAMPLING, LOOP_WINDOW_CHARS,
                             LOOP_MAX_REPEATS, LOOP_CHECK_EVERY,
                             MAX_OUTPUT_TOKENS, PROMPT_ESTIMATE_MARGIN,
                             OUTPUT_HEADROOM_TOKENS)


# A run that carries a client's own document files goes only to services that keep nothing
# and train on nothing. Other runs are routed as before.
PRIVACY = {"zdr": True, "data_collection": "deny"}
# A model that reads PDF files is given the file itself, never a converted copy.
_NATIVE_PDF = ({"id": "file-parser", "pdf": {"engine": "native"}},)


def _files_for(messages: list[dict], upstream_model: str) -> tuple[list[dict], dict]:
    """Attached PDFs in the form this model takes, and what the request needs added."""
    parts = [p for m in messages if isinstance(m.get("content"), list) for p in m["content"]]
    if not any(isinstance(p, dict) and p.get("type") == "file" for p in parts):
        return messages, {}
    from app.services import model_catalog, task_models
    takes_file, takes_image = model_catalog.takes(upstream_model)
    order = task_models.providers_for(upstream_model)
    images, chars, strict = pages.limits(order, task_models.host_limits())
    out = pages.adapt(messages, takes_file, takes_image, images, chars)
    if takes_file:
        return out, {"plugins": list(_NATIVE_PDF), "privacy": True}
    # A raised limit holds only on the hosts it was measured on.
    return out, {"only": order, "privacy": True} if strict else {"privacy": True}


def _unpinned(payload: dict) -> dict:
    """The request without its pinned hosts, still carrying any privacy condition."""
    kept = {k: v for k, v in (payload.get("provider") or {}).items() if k in PRIVACY}
    plain = {k: v for k, v in payload.items() if k != "provider"}
    return {**plain, "provider": kept} if kept else plain


def _add(payload: dict, extra: dict) -> dict:
    if "plugins" in extra:
        payload["plugins"] = extra["plugins"]
    if extra.get("privacy"):
        payload["provider"] = {**PRIVACY, **payload.get("provider", {})}
    if "only" in extra:
        payload["provider"] = {**payload.get("provider", {}), "only": extra["only"], "allow_fallbacks": False}
    return payload


@dataclass
class ModelResult:
    text: str
    model_id: str
    tokens_in: int = 0
    tokens_out: int = 0
    # REPORTED BY THE PROVIDER, NOT ESTIMATED. These were missing from the
    # non-streaming path, so extraction — which uses it — reported zero
    # reasoning and zero cached tokens no matter what it actually used. On a
    # priced bill that is not a cosmetic gap: reasoning is charged at output
    # rates and cached input at a discount, so both columns being blank made
    # extraction look cheaper than it was.
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    raw: dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    trace: dict[str, Any] = field(default_factory=dict)


class ModelRouter:
    def list_models(self, vision_only: bool = False) -> list[dict]:
        """The registry, plainly. Four hardcoded models need no verification."""
        out = [
            {
                "id": mid,
                "label": cfg["label"],
                "provider": cfg["provider"],
                "supports_vision": cfg.get("supports_vision", False),
                "reasoning": cfg.get("reasoning", False),
                "context": cfg.get("context"),
            }
            for mid, cfg in MODEL_REGISTRY.items()
        ]
        return [m for m in out if m["supports_vision"]] if vision_only else out

    def _provider_conf(self, model_id: str) -> dict:
        if model_id in MODEL_REGISTRY:
            provider_name = MODEL_REGISTRY[model_id]["provider"]
            return PROVIDERS[provider_name] | {"name": provider_name}

        # THE CATALOGUE IS NOT THE AUTHORITY ON WHICH MODELS EXIST.
        #
        # This used to reject any id absent from model_catalog._catalog_cache —
        # a cache it read directly and never filled. What used to fill it was
        # the model picker calling /api/models. That picker was removed so firms
        # would never see model names, and with it went the only thing warming
        # the cache. From then on the cache was permanently cold, so EVERY model
        # assigned from the control panel failed validation here, locally,
        # before a request was ever made. Changing the assignment changed
        # nothing, because the assignment was never the problem.
        #
        # OpenRouter is the only provider and is the authority on its own
        # catalogue: a genuinely wrong id comes back as a 404 naming the model,
        # which is a better error than any guess made from stale local state.
        provider_name = _provider_of(model_id)
        return PROVIDERS[provider_name] | {"name": provider_name}

    def _upstream_model(self, model_id: str) -> str:
        """The exact model string to send.

        OpenRouter ids are namespaced by lab (openai/gpt-5.6-terra,
        z-ai/glm-5.2) and must be sent WHOLE — that slash is OpenRouter's, not
        ours. Only OUR "openrouter:" qualifier is stripped. Splitting on the
        slash instead is what turned z-ai/glm-5.2 into glm-5.2 and 404'd.

        A registry 'upstream' override still wins where one exists."""
        cfg = MODEL_REGISTRY.get(model_id, {})
        if "upstream" in cfg:
            return cfg["upstream"]
        return _bare_id(model_id)

    def complete(
        self,
        model_id: str,
        messages: list[dict],
        max_tokens: int | None = 4096,
        temperature: float = 0.0,
        response_json: bool = False,
        timeout: int = 120,
        reasoning_effort: str | None = None,
    ) -> ModelResult:
        trace: dict = {}
        res = self._complete_impl(model_id, messages, max_tokens, temperature,
                                  response_json, timeout, reasoning_effort, trace)
        res.trace = trace
        return res

    def _complete_impl(self, model_id, messages, max_tokens, temperature,
                       response_json, timeout, reasoning_effort, trace) -> ModelResult:
        """Single entry point. messages is OpenAI-style [{role, content}, ...]
        where content may be a string or multimodal parts (text + image_url)."""
        conf = self._provider_conf(model_id)
        api_key = _settings.get(conf["api_key_env"], "")
        # strip the "provider/" prefix -> the provider's own model string
        upstream_model = self._upstream_model(model_id)

        if not api_key:
            # No key configured yet — return a clear, non-crashing signal so the
            # UI can show "configure key" rather than a 500. The seam still works.
            return ModelResult(
                text="",
                model_id=model_id,
                error="No API key has been supplied for model access on this PC. Please tell your supplier.",
            )

        # Anthropic uses its own Messages API (not OpenAI-compatible).
        # Wrapped: this branch used to sit outside the try below, so an
        # exception here escaped complete() and surfaced as a 500 rather than
        # a ModelResult carrying the error. complete() must NEVER raise —
        # every caller treats it as returning a result.
        if conf["name"] == "anthropic":
            try:
                return _anthropic_complete(conf, api_key, model_id,
                                           upstream_model, messages, max_tokens)
            except Exception as e:  # noqa: BLE001
                return ModelResult(text="", model_id=model_id, error=str(e))
        try:
            messages, extra = _files_for(messages, upstream_model)
        except pages.PagesRefused as exc:
            return ModelResult(text="", model_id=model_id, error=str(exc))

        payload = _build_payload(model_id, upstream_model, messages,
                                 max_tokens, temperature, response_json,
                                 reasoning_effort)
        _add(payload, extra)
        _note_request(trace, payload, upstream_model)

        import httpx

        try:
            with net.client(timeout=timeout) as client:
                resp = client.post(
                    f"{conf['base_url']}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=payload,
                )
            if resp.status_code == 401:
                # Key rejected: ask the control plane for the firm's current one
                # and go again, once. See _renewed_key.
                fresh = _renewed_key(api_key)
                if fresh:
                    trace["key_renewed"] = True
                    api_key = fresh
                    with net.client(timeout=timeout) as client:
                        resp = client.post(
                            f"{conf['base_url']}/chat/completions",
                            headers={"Authorization": f"Bearer {api_key}"},
                            json=payload,
                        )
            if resp.status_code == 400:
                # A 400 is often just an unsupported thinking param (GLM on NIM
                # rejects reasoning_effort; some models reject response_format),
                # or an output ceiling that does not fit the context window.
                # Both are recoverable — refit or strip, then retry once.
                msg = _provider_error(resp)
                refit, _room = _refit_max_tokens(payload, msg)
                clean, dropped = (refit, ["max_tokens"]) if refit else _strip_optional(payload, msg)
                if refit:
                    trace["refit"] = _room
                elif dropped:
                    trace["dropped"] = ",".join(dropped)
                if dropped:
                    with net.client(timeout=timeout) as client:
                        resp = client.post(
                            f"{conf['base_url']}/chat/completions",
                            headers={"Authorization": f"Bearer {api_key}"},
                            json=clean,
                        )
            if resp.status_code == 404:
                err404 = _provider_error(resp)
                if "No endpoints found" in err404 and "provider" in payload:
                    # Same logic as the streaming path: strip the pin and retry
                    # plain rather than surfacing a stale-tag failure.
                    plain = _unpinned(payload)
                    trace["pin_dropped"] = True
                    with net.client(timeout=timeout) as client:
                        resp = client.post(
                            f"{conf['base_url']}/chat/completions",
                            headers={"Authorization": f"Bearer {api_key}"},
                            json=plain,
                        )
                    if resp.status_code < 400:
                        pass  # falls through to the normal result path below
                    else:
                        return ModelResult(text="", model_id=model_id,
                                           error=_provider_error(resp))
                else:
                    return ModelResult(text="", model_id=model_id,
                                       error=err404)
            elif resp.status_code >= 400:
                # surface the provider's ACTUAL message (says what's wrong:
                # bad model name, unsupported param, etc.) not a generic 400
                return ModelResult(text="", model_id=model_id,
                                   error=_provider_error(resp))
            data = resp.json()
            choice = data["choices"][0]["message"]["content"]
            usage = data.get("usage", {})
            # Same two nested places the streaming path reads them from.
            _cd = usage.get("completion_tokens_details") or {}
            _pd = usage.get("prompt_tokens_details") or {}
            return ModelResult(
                text=choice,
                model_id=model_id,
                tokens_in=usage.get("prompt_tokens", 0),
                tokens_out=usage.get("completion_tokens", 0),
                reasoning_tokens=_cd.get("reasoning_tokens", 0) or 0,
                cached_tokens=_pd.get("cached_tokens", 0) or 0,
                raw=data,
            )
        except Exception as e:  # noqa: BLE001 — surface any upstream error cleanly
            return ModelResult(text="", model_id=model_id, error=str(e))

    def stream(
        self,
        model_id: str,
        messages: list[dict],
        max_tokens: int | None = 4096,
        temperature: float = 0.0,
        response_json: bool = False,
        reasoning_effort: str | None = None,
    ):
        trace: dict = {}
        for ev in self._stream_impl(model_id, messages, max_tokens, temperature,
                                    response_json, reasoning_effort, trace):
            if ev.get("type") in ("done", "error"):
                ev["trace"] = trace
            yield ev

    def _stream_impl(self, model_id, messages, max_tokens, temperature,
                     response_json, reasoning_effort, trace):
        """Streaming variant. Yields dicts:
          {"type":"delta","text": <chunk>}     — incremental output
          {"type":"done","text": <full>, "tokens_in": n, "tokens_out": n}
          {"type":"error","error": <msg>}
        Same seam/provider/key as complete(); the model is user-selected."""
        conf = self._provider_conf(model_id)
        api_key = _settings.get(conf["api_key_env"], "")
        upstream_model = self._upstream_model(model_id)

        if not api_key:
            yield {"type": "error",
                   "error": "No API key has been supplied for model access on this PC. Please tell your supplier."}
            return

        # Anthropic uses its own Messages API + SSE event shape
        if conf["name"] == "anthropic":
            yield from _anthropic_stream(conf, api_key, model_id, upstream_model,
                                         messages, max_tokens)
            return

        try:
            messages, extra = _files_for(messages, upstream_model)
        except pages.PagesRefused as exc:
            yield {"type": "error", "error": str(exc)}
            return
        payload = _build_payload(model_id, upstream_model, messages,
                                 max_tokens, temperature, response_json,
                                 reasoning_effort)
        _add(payload, extra)
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
        _note_request(trace, payload, upstream_model)

        import httpx, json as _json, time as _time

        # TRANSIENT GATEWAY FAILURES ARE NOT FAILURES.
        # NVIDIA Build answers 502/503/504 when a request was accepted but the
        # endpoint did not produce a first token in time — normally because a
        # large free-tier request is queued behind other users. A short prompt
        # returns instantly and never sees this; a ~0.7 MB prompt carrying the
        # SoA kit hits it routinely, which is why plain chat worked and
        # attaching a case did not.
        #
        # Retrying is safe ONLY before any bytes reach the caller, so the retry
        # decision is made on the status line and never once streaming starts.
        TRANSIENT = {429, 500, 502, 503, 504}
        BACKOFF = [0, 2, 5, 10]

        url = f"{conf['base_url']}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"}

        full = []
        tokens_in = tokens_out = 0
        reasoning_tokens = reasoning_chars = cached_tokens = 0
        served_by = generation_id = None
        finish_reason = None
        unknown_frames: list[str] = []
        last_error = None

        try:
            with net.client(timeout=None) as client:
                for attempt, wait in enumerate(BACKOFF):
                    if wait:
                        _time.sleep(wait)

                    started = False
                    # Fresh per attempt: a retry starts a new stream, and text
                    # carried over from an abandoned one would be counted twice.
                    loop_reasoning = _LoopWatch()
                    loop_content = _LoopWatch()
                    # ONE `with` per attempt. The context manager is entered
                    # exactly once and left by the block — entering it by hand
                    # and re-entering later is what produced
                    # "'_GeneratorContextManager' object has no attribute 'args'".
                    with client.stream("POST", url, headers=headers,
                                       json=payload) as resp:
                        if resp.status_code in TRANSIENT:
                            resp.read()
                            last_error = _provider_error(resp)
                            trace["retries"] = attempt + 1
                            if attempt < len(BACKOFF) - 1:
                                yield {"type": "reasoning",
                                       "text": f"\n[endpoint busy — retrying in "
                                               f"{BACKOFF[attempt + 1]}s]\n"}
                                continue
                            break

                        if resp.status_code >= 400:
                            resp.read()
                            err = _provider_error(resp)
                            if resp.status_code == 401:
                                # Key rejected before any bytes reached the
                                # caller, so a retry is safe. Fetch the firm's
                                # current key and go again, once.
                                fresh = _renewed_key(api_key)
                                if fresh:
                                    trace["key_renewed"] = True
                                    yield {"type": "reasoning",
                                           "text": "\n[model key renewed — "
                                                   "retrying]\n"}
                                    yield from _stream_once(conf, fresh, payload,
                                                            model_id)
                                    return
                            if resp.status_code == 400:
                                # Output ceiling too large for the window? The
                                # endpoint just told us its real numbers — refit
                                # and go again rather than failing the job.
                                refit, room = _refit_max_tokens(payload, err)
                                if refit:
                                    trace["refit"] = room
                                    yield {"type": "reasoning",
                                           "text": f"\n[output ceiling refitted to "
                                                   f"{room:,} tokens to fit this "
                                                   f"endpoint's context]\n"}
                                    yield from _stream_once(conf, api_key, refit,
                                                            model_id)
                                    return
                                clean, dropped = _strip_optional(payload, err)
                                if dropped:
                                    trace["dropped"] = ",".join(dropped)
                                    yield from _stream_once(conf, api_key, clean,
                                                            model_id)
                                    return
                            # 404 "No endpoints found" means the provider
                            # block named nobody that serves this model. The
                            # most common causes:
                            #   - A tag was saved that no longer matches (provider
                            #     renamed, dropped the model, or the tag format
                            #     differs between model versions like glm-5.2 vs
                            #     glm-5.3).
                            #   - The endpoint list was stale when the filter ran,
                            #     so an invalid tag survived.
                            #
                            # A plain call — no provider block — always works as
                            # long as the model itself is live. Losing the pin
                            # costs one cache miss; losing the run costs the whole
                            # prompt. So strip the pin and retry, once, before
                            # surfacing the error to the firm.
                            if (resp.status_code == 404
                                    and "No endpoints found" in err
                                    and "provider" in payload):
                                plain = _unpinned(payload)
                                trace["pin_dropped"] = True
                                yield {"type": "reasoning",
                                       "text": "\n[provider pin had no matching "
                                               "endpoints — retrying without pin]\n"}
                                yield from _stream_once(conf, api_key, plain,
                                                        model_id)
                                return
                            yield {"type": "error", "error": err}
                            return

                        for line in resp.iter_lines():
                            if not line or not line.startswith("data:"):
                                continue
                            data = line[len("data:"):].strip()
                            if data == "[DONE]":
                                break
                            try:
                                obj = _json.loads(data)
                            except Exception:
                                unknown_frames.append(data[:400])
                                continue

                            # IN-BAND ERRORS. NVIDIA can answer HTTP 200 and then
                            # put the failure INSIDE the stream. The old parser
                            # read only `usage` and `choices`, so an error frame
                            # was silently dropped, the loop hit [DONE], and the
                            # caller got an empty completion with no explanation:
                            # the chat just reset with nothing shown. Never again.
                            if isinstance(obj, dict):
                                err_obj = obj.get("error") or obj.get("detail")
                                if err_obj:
                                    msg = (err_obj.get("message") or _json.dumps(err_obj)
                                           if isinstance(err_obj, dict) else str(err_obj))
                                    yield {"type": "error",
                                           "error": f"The provider returned an error mid-stream: {msg}"}
                                    return
                                if not obj.get("choices") and not obj.get("usage"):
                                    # something we don't understand — keep it so an
                                    # empty result can quote it instead of guessing
                                    unknown_frames.append(data[:400])

                            # OpenRouter names the endpoint that actually served
                            # the call, and its own generation id. Both were
                            # being dropped — which is why matching a local run
                            # to an OpenRouter log meant comparing timestamps.
                            if obj.get("provider") and not served_by:
                                served_by = obj["provider"]
                            if obj.get("id") and not generation_id:
                                generation_id = obj["id"]

                            usage = obj.get("usage")
                            if usage:
                                tokens_in = usage.get("prompt_tokens", tokens_in)
                                tokens_out = usage.get("completion_tokens", tokens_out)
                                details = usage.get("completion_tokens_details") or {}
                                reasoning_tokens = details.get("reasoning_tokens",
                                                               reasoning_tokens)
                                # What the cache actually saved this turn, from
                                # the provider — not an estimate.
                                pdetails = usage.get("prompt_tokens_details") or {}
                                cached_tokens = pdetails.get("cached_tokens",
                                                             cached_tokens)
                            for ch in obj.get("choices", []):
                                if ch.get("finish_reason"):
                                    finish_reason = ch["finish_reason"]
                                d = ch.get("delta", {})
                                rc = (d.get("reasoning_content") or d.get("reasoning")
                                      or d.get("thinking"))
                                if rc:
                                    started = True
                                    reasoning_chars += len(rc)
                                    # Abort a loop rather than paying it out. The
                                    # `return` leaves the `with client.stream`
                                    # block, which closes the upstream connection.
                                    if loop_reasoning.add(rc):
                                        _saved = _dump_loop(loop_reasoning,
                                                            "reasoning", model_id)
                                        yield {"type": "error", "error": (
                                            "Stopped: the model was repeating itself, not "
                                            f"reasoning. The same {LOOP_WINDOW_CHARS} characters "
                                            f"appeared {loop_reasoning.hits} times in about "
                                            f"{loop_reasoning.approx_tokens:,} tokens of thinking. "
                                            "This is a decoding loop, not hard thinking — it would "
                                            "have run to the output ceiling and produced nothing. "
                                            "Try again; if it recurs, lower the reasoning level."
                                            + (f" The full text is saved at {_saved} "
                                               "if you want to check the stop was right."
                                               if _saved else ""))}
                                        return
                                    yield {"type": "reasoning", "text": rc}
                                if d.get("content"):
                                    started = True
                                    full.append(d["content"])
                                    if loop_content.add(d["content"]):
                                        _saved = _dump_loop(loop_content,
                                                            "answer", model_id)
                                        yield {"type": "error", "error": (
                                            "Stopped: the answer was repeating itself. The same "
                                            f"{LOOP_WINDOW_CHARS} characters appeared "
                                            f"{loop_content.hits} times, repeating every "
                                            f"{loop_content.period}. The partial text above is "
                                            "all that was produced before the repetition began."
                                            + (f" The full text is saved at {_saved} "
                                               "if you want to check the stop was right."
                                               if _saved else ""))}
                                        return
                                    yield {"type": "delta", "text": d["content"]}

                    text = "".join(full)

                    # THE OUTPUT CEILING COVERS REASONING **AND** VISIBLE TEXT.
                    # A reasoning model on a ~170k-token prompt can spend the
                    # entire budget thinking and emit nothing — the stream ends
                    # cleanly with finish_reason "length" and no content, which
                    # looks exactly like "it thought for a few seconds and then
                    # stopped". Say so, with numbers, instead of returning an
                    # empty answer nobody can explain.
                    # A STREAM MUST NEVER END WITH NOTHING TO SAY.
                    # Empty text has three different causes and they need
                    # different answers, so report which one it was — and if it
                    # is none of them, quote the raw frames the provider sent so
                    # the cause is visible instead of silent.
                    if not text.strip():
                        spent = reasoning_tokens or (reasoning_chars // 4)
                        if spent and finish_reason == "length":
                            # DO NOT tell the user to think less. That advice was
                            # wrong: reasoning is the work, and a run that stops
                            # here has almost always been served a ceiling lower
                            # than the one we asked for — a provider clamps
                            # silently rather than refusing. Name the real number
                            # and point at the endpoint.
                            asked = (f"{max_tokens:,}" if max_tokens is not None
                                     else "the endpoint's default")
                            detail = (
                                f"It reasoned for about {spent:,} tokens and was cut "
                                f"off at {tokens_out:,} output tokens, having asked "
                                f"for {asked}. If those two differ, the endpoint that "
                                f"served this clamped the ceiling — check which "
                                f"provider ran it and whether it is one of the pinned "
                                f"ones.")
                        elif spent:
                            detail = (
                                f"It produced about {spent:,} tokens of reasoning and then "
                                f"stopped"
                                + (f" on '{finish_reason}'" if finish_reason else "")
                                + " without writing an answer.")
                        elif unknown_frames:
                            detail = ("The provider sent no content and no error. Raw "
                                      "response: " + " | ".join(unknown_frames[:3]))
                        else:
                            detail = (
                                "The provider closed the stream immediately with no "
                                "content, no reasoning and no error"
                                + (f" (finish_reason: {finish_reason})" if finish_reason
                                   else "")
                                + f". Prompt was about {tokens_in:,} tokens.")
                        yield {"type": "error",
                               "error": f"The model returned no visible text. {detail}"}
                        return

                    yield {"type": "done", "text": text,
                           "tokens_in": tokens_in, "tokens_out": tokens_out,
                           "reasoning_tokens": reasoning_tokens or (reasoning_chars // 4),
                           "cached_tokens": cached_tokens,
                           "provider_name": served_by,
                           "generation_id": generation_id,
                           "finish_reason": finish_reason}
                    return

                yield {"type": "error",
                       "error": (f"{last_error}  · The endpoint stayed busy across "
                                 f"{len(BACKOFF)} attempts. Large prompts queue on "
                                 f"the free tier — try again in a moment.")}
                return

        except Exception as e:  # noqa: BLE001
            yield {"type": "error", "error": str(e)}



# Params we ADD for thinking control. If a provider rejects one, the request is
# otherwise fine — so strip and retry rather than failing the user's job.
# "reasoning" WAS MISSING, AND THAT IS A REAL BUG.
#
# On OpenRouter the thinking hint is sent as payload["reasoning"] = {"effort": …}
# — the key "reasoning_effort" is only used by the non-OpenRouter branch, and
# OpenRouter is the only provider left. So this tuple named a key that is never
# in the payload, and _strip_optional() could never remove the one parameter it
# most needed to.
#
# The consequence was not that efforts were silently dropped (the fear recorded
# in the handoff) but the opposite and slightly worse: a provider rejecting
# "reasoning" got the identical payload on the retry and failed twice, and the
# firm saw a 400 on a run that a strip would have rescued.
#
# "include_reasoning" goes with it. Asking for thinking to be streamed back is
# no use to a provider that has just refused to think.
_OPTIONAL_PARAMS = ("reasoning", "include_reasoning", "reasoning_effort",
                    "chat_template_kwargs", "response_format")


def _looks_unsupported(msg: str, param: str) -> bool:
    m = (msg or "").lower()
    return param.lower() in m and any(
        w in m for w in ("unsupport", "unknown", "not allowed", "unexpected",
                         "invalid", "extra fields", "not permitted", "additional")
    )


def _strip_optional(payload: dict, error_msg: str) -> tuple[dict, list]:
    """Remove any optional param the provider complained about. If it complained
    without naming one, drop them all — a thinking hint is never worth losing the
    call over."""
    dropped = [p for p in _OPTIONAL_PARAMS
               if p in payload and _looks_unsupported(error_msg, p)]
    if not dropped:
        dropped = [p for p in _OPTIONAL_PARAMS if p in payload]
    clean = {k: v for k, v in payload.items() if k not in dropped}
    return clean, dropped



def _stream_once(conf, api_key, payload, model_id):
    """Run one streaming request and yield seam events. Used for the retry after
    an unsupported param is stripped, so the retry path behaves identically to
    the first attempt."""
    import httpx, json as _json
    full = []
    tokens_in = tokens_out = 0
    reasoning_tokens = cached_tokens = 0
    finish_reason = None
    # Captured here too. The retry dropped both, so a run that took this path
    # could not be matched to its OpenRouter generation record afterwards —
    # which is the one thing needed to check native token counts against a bill.
    served_by = generation_id = None
    try:
        with net.client(timeout=None) as client:
            with client.stream(
                "POST",
                f"{conf['base_url']}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
            ) as resp:
                if resp.status_code >= 400:
                    resp.read()
                    yield {"type": "error", "error": _provider_error(resp)}
                    return
                for line in resp.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = _json.loads(data)
                    except Exception:
                        continue
                    if isinstance(obj, dict) and (obj.get("error") or obj.get("detail")):
                        e = obj.get("error") or obj.get("detail")
                        msg = (e.get("message") or _json.dumps(e)) if isinstance(e, dict) else str(e)
                        yield {"type": "error",
                               "error": f"The provider returned an error mid-stream: {msg}"}
                        return
                    if obj.get("provider") and not served_by:
                        served_by = obj["provider"]
                    if obj.get("id") and not generation_id:
                        generation_id = obj["id"]
                    usage = obj.get("usage")
                    if usage:
                        tokens_in = usage.get("prompt_tokens", tokens_in)
                        tokens_out = usage.get("completion_tokens", tokens_out)
                        reasoning_tokens = (usage.get("completion_tokens_details") or {}
                                            ).get("reasoning_tokens", reasoning_tokens)
                        cached_tokens = (usage.get("prompt_tokens_details") or {}
                                         ).get("cached_tokens", cached_tokens)
                    for ch in obj.get("choices", []):
                        if ch.get("finish_reason"):
                            finish_reason = ch["finish_reason"]
                        d = ch.get("delta", {})
                        # ALL THREE KEYS, as the main loop does. This read only
                        # "reasoning_content". OpenRouter sends "reasoning" for
                        # GLM, so every thinking token arriving here was thrown
                        # away: the provider answered 200, tokens flowed, and
                        # the screen stayed empty behind a blinking cursor.
                        rc = (d.get("reasoning_content") or d.get("reasoning")
                              or d.get("thinking"))
                        if rc:
                            yield {"type": "reasoning", "text": rc}
                        if d.get("content"):
                            full.append(d["content"])
                            yield {"type": "delta", "text": d["content"]}
        text = "".join(full)
        # A STREAM MUST NEVER END WITH NOTHING TO SAY — the same rule the main
        # loop keeps. This yielded done with an empty string, and the browser
        # appends nothing when text is empty, so the reply simply vanished with
        # no error anywhere to explain it.
        if not text.strip():
            yield {"type": "error", "error": (
                "The model returned no visible text on the retry. It produced "
                f"{tokens_out:,} output tokens"
                + (f" of which {reasoning_tokens:,} were reasoning" if reasoning_tokens else "")
                + (f" and stopped on '{finish_reason}'" if finish_reason else "")
                + f". Prompt was about {tokens_in:,} tokens.")}
            return
        yield {"type": "done", "text": text,
               "tokens_in": tokens_in, "tokens_out": tokens_out,
               "reasoning_tokens": reasoning_tokens,
               "cached_tokens": cached_tokens,
               "provider_name": served_by,
               "generation_id": generation_id,
               "finish_reason": finish_reason}
    except Exception as e:  # noqa: BLE001
        yield {"type": "error", "error": str(e)}


router = ModelRouter()


def _provider_of(model_id: str) -> str:
    """Provider for a model that may not be in the registry at all.

    Discovered ids are namespaced "<provider>:<slug>", which is what keeps
    z-ai/glm-5.2 on NVIDIA distinct from the same model on OpenRouter. Anything
    without a prefix falls back to a catalog scan.
    """
    prefix = model_id.split(":", 1)[0]
    if prefix in PROVIDERS and ":" in model_id:
        return prefix
    from app.services import model_catalog
    for name, conf in PROVIDERS.items():
        if not conf.get("discover"):
            continue
        cat = model_catalog._catalog_cache.get(name) or {}
        if model_id in (cat.get("ids") or ()):
            return name
    # OpenRouter is the only provider, so an unqualified id is one of its own.
    return "openrouter"


def _bare_id(model_id: str) -> str:
    """The provider's own slug, with our routing prefix removed."""
    prefix, _, rest = model_id.partition(":")
    return rest if rest and prefix in PROVIDERS else model_id


def _catalog_max_output(provider: str, upstream_model: str):
    """The provider's own declared output ceiling, when it publishes one."""
    from app.services import model_catalog
    cat = model_catalog._catalog_cache.get(provider) or {}
    return ((cat.get("meta") or {}).get(upstream_model) or {}).get("max_output")


def _catalog_context(provider: str, upstream_model: str):
    """The model's context window — the box the prompt AND the answer share."""
    from app.services import model_catalog
    cat = model_catalog._catalog_cache.get(provider) or {}
    return ((cat.get("meta") or {}).get(upstream_model) or {}).get("context")


def _prompt_tokens(messages: list[dict]) -> int:
    """Rough size of the prompt, in tokens, from characters.

    There is no tokenizer here and adding one to be exact would be the wrong
    trade: the estimate is used to work out how much room is LEFT, and the two
    kinds of error are not symmetric. Over-estimate and the answer is a little
    shorter than it could have been. Under-estimate and the request is rejected
    outright. So this counts generously and PROMPT_ESTIMATE_MARGIN adds more on
    top, and _refit_max_tokens remains as the backstop if it is still wrong.

    Multimodal parts are counted by their text and a flat allowance for
    anything else, because an image or a file block is not free either.
    """
    chars = 0
    for m in messages or ():
        content = m.get("content")
        if isinstance(content, str):
            chars += len(content)
        elif isinstance(content, list):
            for part in content:
                if not isinstance(part, dict):
                    continue
                text = part.get("text")
                # A whole page sent as a picture costs about 2,500 tokens.
                chars += len(text) if isinstance(text, str) else 10000 if part.get("type") == "image_url" else 4000
        chars += len(str(m.get("role") or "")) + 8
    return int((chars / 4) * PROMPT_ESTIMATE_MARGIN)


def output_room(provider: str, upstream_model: str, messages: list[dict],
                cap: int = MAX_OUTPUT_TOKENS) -> int | None:
    """How many output tokens this request can actually ask for.

    min(cap, window - prompt - headroom). Returns None when the window is
    unknown, which callers must read as "send no ceiling" rather than as zero —
    a guessed window is how an invented number gets back into the payload.

    THE CAP ALONE IS NOT ENOUGH. A chat resends its whole history every turn, so
    the prompt grows and the room shrinks. At a 300,000 cap the request stops
    fitting once the prompt passes about 748,000 tokens, and the rejection is
    identical to the one this arithmetic exists to prevent.
    """
    window = _catalog_context(provider, upstream_model)
    if not window:
        return None
    room = window - _prompt_tokens(messages) - OUTPUT_HEADROOM_TOKENS
    return max(min(cap, room), 0)


def pinned_providers_for(model_slug: str, order: list[str]):
    """Pinned providers that serve this model. Lazy import — model_catalog
    imports the router for probing, so module level would cycle."""
    from app.services.model_catalog import pinned_providers_for as _f
    try:
        return _f(model_slug, order)
    except Exception:      # noqa: BLE001
        return []          # cannot verify -> do not pin -> the call still works


def pinned_output_ceiling(model_slug: str, order: list[str]):
    """Lowest ceiling across the pinned endpoints. Imported lazily — model_catalog
    imports the router for probing, so a module-level import would cycle.

    NOT USED BY _build_payload, AND MUST NOT BE. It reports what an endpoint
    will emit, which on these endpoints equals the whole context window. Sent as
    max_tokens it leaves no room for the prompt and the request is rejected
    before it runs. Kept for diagnostics only."""
    from app.services.model_catalog import pinned_output_ceiling as _p
    try:
        return _p(model_slug, order)
    except Exception:      # noqa: BLE001
        return None


def _with_cache_control(messages: list[dict]) -> list[dict]:
    """Mark the large, unchanging prefix so the provider bills it once.

    A case-bound chat resends the SAME ~190k-token SoA kit and CCM on every
    single message. Without a cache breakpoint every turn is charged at full
    input price — the logs showed cached_tokens: 0 across an entire run, which
    is the single largest avoidable cost in the app.

    OpenRouter's convention (Anthropic's, adopted across its providers) is a
    cache_control marker on a content PART, so the string content becomes a
    one-element array. Applied to at most the first two large blocks — the kit
    (system) and the CCM (first user turn) — because breakpoints are a limited
    resource and those two are the only genuinely stable ones. Everything after
    them changes every turn and must not be marked.

    Small messages are skipped: providers will not cache below a minimum block
    size, so a breakpoint there spends a slot and buys nothing.
    """
    MIN_CACHEABLE_CHARS = 8000        # ~2k tokens, under any provider's floor
    MAX_BREAKPOINTS = 2

    out, used = [], 0
    for m in messages:
        content = m.get("content")
        if (used < MAX_BREAKPOINTS and isinstance(content, str)
                and len(content) >= MIN_CACHEABLE_CHARS):
            out.append({**m, "content": [{
                "type": "text",
                "text": content,
                "cache_control": {"type": "ephemeral"},
            }]})
            used += 1
        else:
            out.append(m)
    return out


def _dump_loop(watch, kind: str, model_id: str) -> str | None:
    """Write what the guard was looking at when it stopped a run.

    WHY. When the guard trips it discards everything and reports a fragment, so
    nobody can tell a real loop from a false positive — which is exactly the
    position a false positive leaves you in: the run is dead, the prompt is
    spent, and the only evidence is the last few hundred characters. Deciding
    whether the stop was justified meant reasoning from a fragment.

    With the file, it is a ten second check: open it, search for a repeated
    param_id, and know.

    LOCAL ONLY, ALWAYS. This is model output and on an extraction it contains
    the client's own figures, so it goes in the data directory beside the case
    files it came from and NEVER near telemetry — the event allowlist carries
    counts and no content, deliberately, and this must not become the exception.
    """
    try:
        folder = DATA_ROOT / "loop-dumps"
        folder.mkdir(parents=True, exist_ok=True)

        # Oldest first, keep the last twenty. A guard that fills a host's disk
        # is a worse fault than the one it was written to catch.
        existing = sorted(folder.glob("*.txt"))
        for stale in existing[:-19]:
            try:
                stale.unlink()
            except OSError:
                pass

        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        path = folder / f"{stamp}-{kind}.txt"
        body = "".join(watch._buf)
        path.write_text(
            f"stopped: {kind} judged to be repeating\n"
            f"when:    {_dt.datetime.now().isoformat(timespec='seconds')}\n"
            f"model:   {model_id}\n"
            f"period:  {watch.period} characters repeating\n"
            f"length:  {len(body):,} characters\n"
            f"\nEverything the guard had, in full, below. If the repeated unit\n"
            f"turns out to differ each time — a new param_id, a new label — the\n"
            f"stop was wrong and loop_watch_test.py wants that shape adding.\n"
            f"{'-' * 72}\n{body}", encoding="utf-8")
        return str(path)
    except Exception:          # noqa: BLE001 — diagnostics must never add a fault
        return None


class _LoopWatch:
    """Spots a stream that has stopped producing and started repeating.

    A degenerate loop looks EXACTLY like healthy work from outside: HTTP 200,
    tokens flowing, no error anywhere. It ends only when the output ceiling cuts
    it off, having written nothing usable — and the whole run is billed. One such
    run repeated the same paragraph roughly thirty times over 11 minutes.

    The test is deliberately blunt: take the most recent window of text and count
    how many times it already appears in what has been produced. Genuine prose
    does not repeat 240 consecutive characters four times; a stuck model does it
    within seconds. Whitespace is normalised so re-indentation does not disguise
    it. Checking every few thousand characters keeps the scan cheap.
    """

    def __init__(self, window: int = LOOP_WINDOW_CHARS,
                 repeats: int = LOOP_MAX_REPEATS,
                 check_every: int = LOOP_CHECK_EVERY,
                 max_period_factor: int = 8):
        self.window, self.repeats, self.check_every = window, repeats, check_every
        # How far apart two occurrences may be and still count as a loop rather
        # than as document structure. Eight windows is far wider than any real
        # degenerate repeat and far narrower than a page of JSON.
        self.max_period_factor = max_period_factor
        self._buf: list[str] = []
        self._len = 0
        self._next_check = check_every
        self.hits = 0
        self.period = 0

    def add(self, text: str) -> bool:
        """True once the stream is judged to be looping."""
        if not text:
            return False
        self._buf.append(text)
        self._len += len(text)
        if self._len < self._next_check or self._len < self.window * self.repeats:
            return False
        self._next_check = self._len + self.check_every

        whole = " ".join("".join(self._buf).split())
        if len(whole) < self.window * self.repeats:
            return False
        tail = whole[-self.window:]

        # PERIODIC, NOT MERELY FREQUENT.
        #
        # This counted how often the tail appeared ANYWHERE and tripped at four.
        # That is true of a stuck decoder and equally true of correct structured
        # output: an extraction writes one JSON object per parameter, and every
        # zero-valued parameter from the same document and page ends in a
        # byte-identical run of boilerplate —
        #
        #   "status": "established", "canonical_ref": null, "derived_from":
        #   null, "answered_ref": null, "provenance": [ { "doc_id": "d3",
        #   "excerpt": "0", "page": 34, ... } ], "corroborated_by": [], ...
        #
        # — because param_id, label, value and unit all fall OUTSIDE a 240
        # character window. A real CCM has dozens of those, so a healthy run was
        # killed after about two thousand characters of perfectly valid JSON,
        # having spent its whole prompt.
        #
        # Counting threw away the positions, which is where the difference
        # lives. A loop repeats back to back and nothing else is produced
        # between; a schema scatters identical boilerplate BETWEEN varying
        # content. So measure the period instead: find where the tail last
        # appeared before now, and ask whether the text since is simply that
        # stretch copied over and over. In a loop it is exactly that. In JSON it
        # is not, because the param_id changed every time.
        # end = len - 1 rather than len - window, so overlapping occurrences
        # count. Both bounds DETECT a loop correctly — bounding at len - window
        # returns a multiple of the true period, and a text periodic at 43 is
        # periodic at 258 as well, so the comparison below still holds. What
        # differs is the number reported: 43 is the truth and 258 is an artefact
        # of where the search stopped, and this figure now goes into the dump
        # that someone reads when deciding whether a stop was justified.
        prev = whole.rfind(tail, 0, len(whole) - 1)
        if prev < 0:
            return False
        period = len(whole) - self.window - prev
        if period <= 0 or period > self.window * self.max_period_factor:
            # A period longer than this is not a decoder stuck on a phrase, it
            # is a document with recurring structure. Bounded so the comparison
            # below stays cheap as well as meaningful.
            return False

        span = period * self.repeats
        if len(whole) < span:
            return False
        recent, unit = whole[-span:], whole[-period:]
        if recent != unit * self.repeats:
            return False
        self.hits = self.repeats
        self.period = period
        return True

    @property
    def approx_tokens(self) -> int:
        return self._len // 4


def _build_payload(model_id, upstream_model, messages, max_tokens, temperature,
                   response_json, reasoning_effort=None):
    """Build the chat-completions body, field-for-field like the calls that are
    KNOWN to work against NVIDIA Build.

    Reasoning control is sent ONLY where the model's endpoint documents it, and
    only when a real level is chosen. "auto" (and None) send NOTHING - that is
    the default for Inkling and the only option for GLM 5.2, whose published
    snippet carries no reasoning field at all.

    Pinning Inkling to "high" was a real bug: against a ~170k-token prompt it
    spent its whole output budget thinking and returned no visible text, which
    looked like the kit being rejected. It never was.
    """
    cfg = MODEL_REGISTRY.get(model_id, {})
    provider = cfg.get("provider") or _provider_of(model_id)
    is_openai_gpt5 = model_id.startswith("openai/gpt-5") and provider != "openrouter"
    payload: dict = {"model": upstream_model, "messages": messages}

    # NO OUTPUT CEILING OF OURS. max_tokens=None means the field is OMITTED.
    #
    # It used to mean "look one up and send that", and every ceiling this code
    # can find is an endpoint's max_completion_tokens. On the endpoints this app
    # pins, that figure IS THE CONTEXT WINDOW — Decart declares 1,048,576 output
    # on a 1,048,576 window, CoreWeave 262,144 on 262,144. Input and output
    # share one window, so asking for the whole of it leaves nothing for the
    # prompt and OpenRouter refuses the request before it runs:
    #
    #   "this endpoint's maximum context length is 262144 tokens. however, you
    #    requested about 471507 tokens (209363 of text input, 262144 in the
    #    output)"
    #
    # That 400 fired on every case-bound send, on both endpoints, and was never
    # visible because _refit_max_tokens caught it and retried. What the refit
    # then handed back was the whole remaining window as an output budget.
    #
    # A caller that passes a real number still gets it, clamped to what the
    # endpoint declares. That path cannot overflow, because those numbers are
    # small and their callers check the room first — see readiness.py, which
    # refuses the run outright when prompt + REVIEW_MAX_OUTPUT exceeds context.
    key = "max_completion_tokens" if is_openai_gpt5 else "max_tokens"
    if max_tokens is None:
        # The cap, or whatever room is left after the prompt — whichever is
        # smaller. Unknown window means no ceiling at all rather than a guess.
        room = output_room(provider, upstream_model, messages)
        if room:
            payload[key] = room
    else:
        ceiling = cfg.get("max_output") or _catalog_max_output(provider, upstream_model)
        if ceiling:
            max_tokens = min(max_tokens, ceiling)
        # A caller's own number still has to fit beside the prompt. Review asks
        # 64,000 and checks the room itself, but nothing forced it to.
        room = output_room(provider, upstream_model, messages, cap=max_tokens)
        payload[key] = room if room else max_tokens

    if not is_openai_gpt5:
        if provider == "openrouter":
            # Registry values still win where one exists; otherwise the reasoning
            # defaults apply instead of the caller's 0.0. NO SEED — see config.
            temp = cfg.get("temperature", OPENROUTER_SAMPLING.get("temperature"))
            top_p = cfg.get("top_p", OPENROUTER_SAMPLING.get("top_p"))
            if temp is not None:
                payload["temperature"] = temp
            if top_p is not None:
                payload["top_p"] = top_p
        else:
            temp = cfg.get("temperature", temperature)
            if temp is not None:
                payload["temperature"] = temp
            if cfg.get("top_p") is not None:
                payload["top_p"] = cfg["top_p"]
            if isinstance(cfg.get("seed"), int):
                payload["seed"] = cfg["seed"]

    effort = reasoning_effort if reasoning_effort is not None else cfg.get("default_reasoning")

    if provider == "openrouter":
        # WHO MAY SERVE THIS MODEL — chosen on the control panel, per model.
        #
        # The old pin was one global list in config.py applied to every model,
        # which is why a GLM-only pin went out on an OpenAI request and came
        # back "No endpoints found for openai/gpt-5.6-terra". Providers belong
        # to a model, so they are stored against the model and nothing else.
        #
        # allow_fallbacks is False so the shortlist is the whole field: primary,
        # then the named fallback, then fail. Within the list OpenRouter still
        # walks in order — an observed run went CoreWeave 429 -> Decart 200 —
        # which is the point of naming a second one.
        #
        # THIS ALSO PROTECTS THE CACHE. Prompt caching is per endpoint, so a
        # turn that lands somewhere new pays full input price on a prompt that
        # can run to hundreds of thousands of tokens. _with_cache_control marks
        # the kit and CCM for exactly this and buys nothing if the endpoint
        # keeps moving.
        #
        # Nothing configured means NO provider block at all — a plain call.
        try:
            from app.services import task_models as _tm
            _order = _tm.providers_for(upstream_model)
        except Exception:      # noqa: BLE001 — a bad table must not stop a run
            _order = []

        # FILTERED AGAINST THE ENDPOINTS THAT ACTUALLY SERVE THIS MODEL.
        #
        # A shortlist is only a shortlist: with allow_fallbacks False, OpenRouter
        # may use nobody outside it. So a shortlist naming endpoints that do not
        # serve the model leaves it with nowhere to route and it answers 404 —
        # "No endpoints found for z-ai/glm-5.3" — on a model that is perfectly
        # fine. A pin can go wrong long after it was set: a provider drops a
        # model, a tag is renamed, or the pin is simply carried over from
        # another model.
        #
        # pinned_providers_for returns [] both when nothing matches AND when the
        # endpoint list cannot be read, and [] here means NO provider block at
        # all. That trade is deliberate: an unpinned call works and costs a
        # cache miss, while a pin matching nothing fails every time. Losing the
        # pin is recoverable; losing the run is not.
        if _order:
            _order = pinned_providers_for(upstream_model, _order)
        if _order:
            # allow_fallbacks: True — the order list is a PREFERENCE, not a mandate.
            #
            # With False, a single provider being momentarily busy returns a
            # hard 404 with no recovery. NovitaAI, DigitalOcean, DeepInfra —
            # all failed this way: correct slugs, correct model, provider
            # available in principle, but a brief hiccup and no fallback
            # allowed = the run dies. Unpinned works because OpenRouter's
            # default is True, which is why removing the pin always "fixes" it.
            #
            # With True, OpenRouter tries your preferred provider first and
            # falls back if unavailable. You get your preferred provider on the
            # vast majority of turns and a working call on all of them.
            # A cache miss on the rare fallback turn costs tokens; a hard 404
            # costs the entire run and its whole prompt.
            payload["provider"] = {"order": _order, "allow_fallbacks": True}

        # A PLAIN CALL WHERE NOTHING IS PINNED.
        #
        # This used to send provider.order with allow_fallbacks, pinning the
        # request to named endpoints. Two reasons it is gone:
        #
        #   * It did not do what its own comment claimed. allow_fallbacks=False
        #     only bars endpoints OUTSIDE the list; within the list OpenRouter
        #     still walks it. An observed run went CoreWeave 429 -> Decart 200,
        #     which is a fallback, from a payload that had asked for none.
        #   * It was the hook the output ceiling hung off. Fixing the shortlist
        #     was made to look like the same job as fixing the ceiling, and they
        #     were never the same job.
        #
        # OpenRouter routes on its own now. Model in, answer out. The pin
        # constants stay in config so this can be put back deliberately rather
        # than reconstructed from memory.

        # Bill the kit and CCM once instead of once per turn.
        payload["messages"] = _with_cache_control(payload["messages"])
        # Ask for the detailed accounting so cached_tokens comes back and the
        # saving is visible rather than assumed.
        payload["usage"] = {"include": True}

        # ONE shape for every lab behind OpenRouter. `include_reasoning` asks for
        # the thinking to be streamed back rather than hidden, which is what lets
        # the UI show reasoning as it happens instead of a silent wait.
        #
        # NO reasoning budget is sent, deliberately. Reasoning IS the work on an
        # SoA; capping it to force visible text out buys a document that is
        # worse, not a document that is finished. Room comes from max_tokens
        # above, never from thinking less.
        if effort and effort != "auto":
            payload["reasoning"] = {"effort": effort}
            payload["include_reasoning"] = True
        elif effort != "none":
            payload["include_reasoning"] = True
    else:
        options = cfg.get("reasoning_options") or []
        if options and effort and effort != "auto" and effort in options:
            payload["reasoning_effort"] = effort

    if response_json:
        payload["response_format"] = {"type": "json_object"}

    return payload

def _refit_max_tokens(payload: dict, error_msg: str) -> tuple[dict | None, int | None]:
    """Asking an endpoint for its full declared output can overflow its CONTEXT,
    because prompt + max_tokens must both fit inside one window. OpenRouter
    rejects that up front and, usefully, states the real numbers:

        this endpoint's maximum context length is 262144 tokens. however, you
        requested about 471507 tokens (209363 of text input, 262144 in the output)

    Rather than guessing a safe ceiling in advance — which is exactly the kind of
    invented number that caused this — read the endpoint's own figures out of its
    complaint and retry once with the largest output that genuinely fits.
    Returns (None, None) when the error is not this one.
    """
    import re
    msg = error_msg or ""
    ctx = re.search(r"context length is\s+(\d+)", msg, re.I)
    inp = re.search(r"([\d,]+)\s+of text input", msg, re.I)
    if not ctx:
        return None, None
    limit = int(ctx.group(1))
    used = int(inp.group(1).replace(",", "")) if inp else 0
    key = "max_completion_tokens" if "max_completion_tokens" in payload else "max_tokens"
    if key not in payload:
        return None, None
    # 256 tokens of slack: the input figure is the provider's own count, but the
    # boundary is theirs to enforce and landing exactly on it helps nobody.
    room = limit - used - 256
    if room < 1024 or room >= payload[key]:
        return None, None       # nothing meaningful left, or no shrink needed
    return {**payload, key: room}, room


# AN EXPIRED OR ROTATED KEY, RECOVERED WITHOUT ANYBODY DOING ANYTHING.
#
# Each firm has its own OpenRouter key and its own expiry. When one stops
# working OpenRouter answers 401, and until now the run simply failed until
# somebody re-entered the licence key. The control plane hands the current key
# down on every heartbeat, so the cure for a 401 is to ask for it NOW rather
# than wait up to an hour: renew, then retry the call once.
#
# TWO LIMITS. The refresh is rate-limited, because a key that is genuinely dead
# at both ends would otherwise make every call hammer the control plane. And a
# key that already changed since the failing call started (a background
# check-in got there first) is used straight away without another request.
_KEY_REFRESH_GAP_SECONDS = 60.0
_last_key_refresh = 0.0


def _renewed_key(rejected_key: str) -> Optional[str]:
    """A different model key than the one just rejected, or None.

    Never raises: the caller is already on a failure path and must be able to
    carry on and report the original error.
    """
    global _last_key_refresh
    import time as _time
    try:
        conf = PROVIDERS.get("openrouter") or {}
        env_name = conf.get("api_key_env", "PP_OPENROUTER_API_KEY")
        current = str(_settings.get(env_name, "") or "")
        if current and current != rejected_key:
            return current
        now = _time.time()
        if now - _last_key_refresh < _KEY_REFRESH_GAP_SECONDS:
            return None
        _last_key_refresh = now
        from app.services import telemetry
        telemetry.hello()
        fresh = str(_settings.get(env_name, "") or "")
        return fresh if fresh and fresh != rejected_key else None
    except Exception:      # noqa: BLE001
        return None


def _note_request(trace: dict, payload: dict, upstream_model: str = "") -> None:
    """What was actually sent, so a later reader can compare it with what was asked."""
    try:
        if upstream_model and "provider" not in payload:
            from app.services import task_models as _tm
            wanted = _tm.providers_for(upstream_model)
            if wanted:
                trace["pin_ignored"] = ",".join(wanted)
        r = payload.get("reasoning")
        effort = r.get("effort") if isinstance(r, dict) else payload.get("reasoning_effort")
        if effort:
            trace["effort"] = str(effort)
        out = payload.get("max_tokens") or payload.get("max_completion_tokens")
        if out:
            trace["max_out"] = int(out)
        prov = payload.get("provider")
        if isinstance(prov, dict) and prov.get("order"):
            trace["pin"] = [str(x) for x in list(prov["order"])[:5]]
    except Exception:      # noqa: BLE001
        pass


def _provider_error(resp) -> str:
    """Turn a provider 4xx/5xx into a readable message. OpenAI/NVIDIA return a
    JSON body like {"error": {"message": "...", "type": "...", "code": "..."}}.
    We surface that message verbatim so the UI shows the REAL reason (e.g.
    'The model gpt-5.6-sol does not exist' or 'Unsupported parameter')."""
    try:
        body = resp.json()
        err = body.get("error") or body
        msg = err.get("message") if isinstance(err, dict) else str(err)
        code = err.get("code") if isinstance(err, dict) else None
        detail = msg or str(body)
        meta = err.get("metadata") if isinstance(err, dict) else None
        extra = ""
        if isinstance(meta, dict):
            who = meta.get("provider_name")
            raw = meta.get("raw")
            if raw is not None and not isinstance(raw, str):
                raw = str(raw)
            extra = ((f" [provider: {who}]" if who else "")
                     + (f" [raw: {raw[:240]}]" if raw else ""))
        return f"{resp.status_code}: {detail}" + (f" (code: {code})" if code else "") + extra
    except Exception:
        return f"{resp.status_code}: {resp.text[:400]}"


# ============================================================================
# Anthropic (Claude) — native Messages API (NOT OpenAI-compatible)
# ============================================================================
# Differences handled here:
#   - endpoint /v1/messages, header x-api-key + anthropic-version
#   - system prompt is a TOP-LEVEL field, not a message with role "system"
#   - content parts: image -> {type:image, source:{type:base64,...}};
#     PDF -> {type:document, source:{type:base64, media_type:application/pdf}}
#   - reasoning depth via output_config:{effort:...}; NO extended thinking
#     (thinking field omitted entirely, per requirement)
#   - streaming is SSE with event types content_block_delta / message_delta

_ANTHROPIC_VERSION = "2023-06-01"


def _to_anthropic(messages, model_id):
    """Convert OpenAI-style messages to Anthropic (system, messages, effort).

    Returns (system_text, anthropic_messages, effort). Effort is taken from the
    model registry note if present; defaults to 'medium' for extraction use.
    """
    from app.core.config import MODEL_REGISTRY
    system_text = ""
    out_msgs = []
    for m in messages:
        if m["role"] == "system":
            # collect system text (may be a string)
            system_text += (m["content"] if isinstance(m["content"], str) else "")
            continue
        content = m["content"]
        if isinstance(content, str):
            out_msgs.append({"role": m["role"], "content": content})
            continue
        # multimodal parts -> Anthropic content blocks
        blocks = []
        for part in content:
            t = part.get("type")
            if t == "text":
                blocks.append({"type": "text", "text": part["text"]})
            elif t == "image_url":
                url = part["image_url"]["url"]
                # data URL: data:<mime>;base64,<data>
                mime, b64 = _split_data_url(url)
                blocks.append({
                    "type": "image",
                    "source": {"type": "base64", "media_type": mime, "data": b64},
                })
            elif t == "file":
                # OpenAI PDF file part -> Anthropic document block
                fd = part["file"]["file_data"]
                mime, b64 = _split_data_url(fd)
                blocks.append({
                    "type": "document",
                    "source": {"type": "base64", "media_type": mime or "application/pdf", "data": b64},
                })
        out_msgs.append({"role": m["role"], "content": blocks})

    effort = MODEL_REGISTRY.get(model_id, {}).get("effort", "medium")
    return system_text, out_msgs, effort


def _split_data_url(url):
    """'data:<mime>;base64,<data>' -> (mime, data). Tolerant of missing prefix."""
    if url.startswith("data:") and ";base64," in url:
        head, b64 = url.split(";base64,", 1)
        mime = head[len("data:"):]
        return mime, b64
    return "application/octet-stream", url


def _anthropic_payload(upstream_model, system_text, msgs, effort, max_tokens):
    """Build the /v1/messages body. NO thinking field (adaptive thinking off) —
    effort still controls reasoning depth via output_config.

    Unlike the OpenAI-compatible endpoints, Anthropic's API REQUIRES max_tokens
    and rejects the request without it. So an uncapped caller (max_tokens=None)
    gets a high value here rather than an omitted field — this is the one place
    a number is unavoidable, and it is the protocol's requirement, not ours."""
    payload = {
        "model": upstream_model,
        "max_tokens": max_tokens if max_tokens is not None else 64000,
        "messages": msgs,
        "output_config": {"effort": effort},
        # thinking field intentionally OMITTED -> runs without extended thinking
    }
    if system_text.strip():
        payload["system"] = system_text
    return payload


def _anthropic_complete(conf, api_key, model_id, upstream_model, messages, max_tokens):
    import httpx
    system_text, msgs, effort = _to_anthropic(messages, model_id)
    payload = _anthropic_payload(upstream_model, system_text, msgs, effort, max_tokens)
    try:
        with net.client(timeout=180) as client:
            resp = client.post(
                f"{conf['base_url']}/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": _ANTHROPIC_VERSION,
                    "content-type": "application/json",
                },
                json=payload,
            )
        if resp.status_code >= 400:
            return ModelResult(text="", model_id=model_id, error=_provider_error(resp))
        data = resp.json()
        # concatenate all text blocks
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage", {})
        return ModelResult(
            text=text, model_id=model_id,
            tokens_in=usage.get("input_tokens", 0),
            tokens_out=usage.get("output_tokens", 0),
            raw=data,
        )
    except Exception as e:  # noqa: BLE001
        return ModelResult(text="", model_id=model_id, error=str(e))


def _anthropic_stream(conf, api_key, model_id, upstream_model, messages, max_tokens):
    import httpx, json as _json
    system_text, msgs, effort = _to_anthropic(messages, model_id)
    payload = _anthropic_payload(upstream_model, system_text, msgs, effort, max_tokens)
    payload["stream"] = True

    full = []
    tokens_in = tokens_out = 0
    try:
        with net.client(timeout=None) as client:
            with client.stream(
                "POST",
                f"{conf['base_url']}/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": _ANTHROPIC_VERSION,
                    "content-type": "application/json",
                },
                json=payload,
            ) as resp:
                if resp.status_code >= 400:
                    resp.read()
                    yield {"type": "error", "error": _provider_error(resp)}
                    return
                for line in resp.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    try:
                        obj = _json.loads(data)
                    except Exception:
                        continue
                    et = obj.get("type")
                    if et == "message_start":
                        u = obj.get("message", {}).get("usage", {})
                        tokens_in = u.get("input_tokens", tokens_in)
                    elif et == "content_block_delta":
                        delta = obj.get("delta", {})
                        if delta.get("type") == "text_delta":
                            txt = delta.get("text", "")
                            if txt:
                                full.append(txt)
                                yield {"type": "delta", "text": txt}
                    elif et == "message_delta":
                        u = obj.get("usage", {})
                        tokens_out = u.get("output_tokens", tokens_out)
        yield {"type": "done", "text": "".join(full),
               "tokens_in": tokens_in, "tokens_out": tokens_out}
    except Exception as e:  # noqa: BLE001
        yield {"type": "error", "error": str(e)}
