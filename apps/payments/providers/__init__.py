"""Payment providers behind small clients, each with a fake for tests and local development.

PAYMENTS_BACKEND=fake (default) uses the fakes; live uses SasaPay and Paystack.
(get_… names: plain `sasapay` would be shadowed by the sasapay submodule once it is imported.)
"""

from apps.integrations import config


def get_sasapay():
    if config.get("PAYMENTS_BACKEND") == "live":
        from .sasapay import SasaPay

        return SasaPay()
    from .fake import FakeSasaPay

    return FakeSasaPay()


def get_paystack():
    if config.get("PAYMENTS_BACKEND") == "live":
        from .paystack import Paystack

        return Paystack()
    from .fake import FakePaystack

    return FakePaystack()
