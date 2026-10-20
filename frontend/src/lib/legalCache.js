// The copyright notice and terms, fetched once per page load and shared.
//
// Several screens show them (the sign-in page, the terms gate, Settings, the
// sidebar link) and each fetching its own copy would be four identical requests.
// A failed fetch is not cached, so a screen opened after the server comes back
// still gets the text.
import { api } from "../api/client";

let pending = null;
let value = null;

export function legalNotice() {
  if (value) return Promise.resolve(value);
  if (!pending) {
    pending = api.legalNotice()
      .then((v) => { value = v; return v; })
      .finally(() => { pending = null; });
  }
  return pending;
}

// After the supplier changes the terms the next page load picks the new text up;
// this lets a screen that has just seen a version change fetch again.
export function forgetLegalNotice() { value = null; }
