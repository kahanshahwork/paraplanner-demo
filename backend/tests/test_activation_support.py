"""
One line for a test suite that needs a licensed installation.

WHY EVERY SUITE SUDDENLY NEEDS THIS. Signup now refuses on an installation that
has not been activated, which is the whole point of the change — an unlicensed
machine must not be able to create a working-looking app. Every existing suite
signed up on a blank install, so every one of them started failing with an
error about teams that had nothing to do with what it was testing.

Adding this beside the PP_DATA_ROOT line is the fix. Nothing here talks to a
network: it writes the four values a real activation would have written, which
is exactly the state a suite wants to begin from.

    import test_activation_support                # noqa: F401  (licenses this install)

Import it AFTER PP_DATA_ROOT is set and BEFORE the first signup, like the
app.core.settings import it sits next to.
"""
from __future__ import annotations

from app.core import settings as _st

# The firm name matches the demo data the suites already assert against, so a
# test checking that the first team is named for the firm keeps working.
TEST_FIRM = "Bridge Point Consultancy"


def license_this_install(firm: str = TEST_FIRM) -> None:
    """Put this installation into the state a successful activation leaves.

    Deliberately writes through set_many() rather than poking the cache, so the
    same notifications fire that would fire in production — a suite that
    bypassed them would be testing a configuration path no real install takes.
    """
    _st.set_many({
        "PP_FIRM_NAME": firm,
        "PP_KIT_API_KEY": "pp1.dGVzdA.testsecret",
        "PP_KIT_API_URL": "https://kits.test.invalid",
        # .invalid is reserved and cannot resolve, so a suite that accidentally
        # reports usage fails fast and locally instead of posting a test run to
        # a real control plane.
        "PP_CONTROL_URL": "https://control.test.invalid",
        "PP_OPENROUTER_API_KEY": "sk-test-not-a-real-key",
        "PP_MACHINE_STATUS": "active",
    })


license_this_install()
