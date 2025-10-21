from __future__ import annotations

import time
from typing import Any, Dict, Iterable, Optional, Union

import httpx

from .errors import (
    ActivationAlreadyCanceledError,
    ActivationCanceledError,
    AnyMessageError,
    DomainError,
    EmailBannedError,
    HTTPStatusError,
    InvalidTokenError,
    MessageWaitTimeoutError,
    NoActivationError,
    NoBalanceError,
    NoEmailsAvailableError,
    SiteError,
    UnexpectedAPIResponseError,
)
from .models import Activation


class AnyMessageClient:
    """Synchronous client for AnyMessage email activation API.

    Example:
        client = AnyMessageClient(token="your-token")
        balance = client.get_balance()
        activation = client.order_email(site="instagram.com", domain=["gmx", "hotmail"]) 
        html = client.wait_for_message(activation.id, preview=True, timeout_seconds=120)
    """

    def __init__(
        self,
        token: str,
        *,
        base_url: str = "https://api.anymessage.shop",
        timeout_seconds: float = 30.0,
        user_agent: str = "anymessage-python/0.1.0",
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self._token = token
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout_seconds,
            headers={"User-Agent": user_agent},
            transport=transport,
        )

    # --- Lifecycle -------------------------------------------------------
    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "AnyMessageClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:  # type: ignore[override]
        self.close()

    # --- Helpers ---------------------------------------------------------
    def _get(self, path: str, params: Dict[str, Any]) -> httpx.Response:
        # Always include token
        merged_params = {"token": self._token}
        merged_params.update(params)
        resp = self._client.get(path, params=merged_params)
        if resp.status_code >= 400:
            raise HTTPStatusError(resp.status_code, resp.text)
        return resp

    @staticmethod
    def _raise_for_api_error(value: str) -> None:
        mapping = {
            "token": InvalidTokenError,
            "site": SiteError,
            "domain": DomainError,
            "no emails": NoEmailsAvailableError,
            "no balance": NoBalanceError,
            "email banned": EmailBannedError,
            "no activation": NoActivationError,
            "activation canceled": ActivationCanceledError,
            "activation already canceled": ActivationAlreadyCanceledError,
        }
        exc = mapping.get(value)
        if exc is not None:
            raise exc(value)
        raise AnyMessageError(value)

    @staticmethod
    def _ensure_json(resp: httpx.Response) -> Dict[str, Any]:
        try:
            return resp.json()
        except Exception as exc:  # pragma: no cover - defensive guard
            raise UnexpectedAPIResponseError(
                f"Expected JSON, got: {resp.text[:200]}"
            ) from exc

    # --- API methods -----------------------------------------------------
    def get_balance(self) -> float:
        """Return account balance as float.

        GET /user/balance?token=...
        """
        resp = self._get("/user/balance", {})
        data = self._ensure_json(resp)
        status = data.get("status")
        if status == "success":
            # API shows balance as string like "1.0"
            balance_raw = data.get("balance", "0")
            try:
                return float(balance_raw)
            except (TypeError, ValueError) as exc:
                raise UnexpectedAPIResponseError(
                    f"Unparsable balance: {balance_raw!r}"
                ) from exc
        if status == "error":
            value = str(data.get("value", ""))
            self._raise_for_api_error(value)
        raise UnexpectedAPIResponseError(f"Unexpected payload: {data!r}")

    def email_quantity(self, site: str) -> Dict[str, Any]:
        """Return available emails info for a site (raw data dict)."""
        resp = self._get("/email/quantity", {"site": site})
        data = self._ensure_json(resp)
        status = data.get("status")
        if status == "success":
            return dict(data.get("data") or {})
        if status == "error":
            value = str(data.get("value", ""))
            self._raise_for_api_error(value)
        raise UnexpectedAPIResponseError(f"Unexpected payload: {data!r}")

    def order_email(
        self,
        *,
        site: str,
        domain: Union[str, Iterable[str]],
        regex: Optional[str] = None,
        subject: Optional[str] = None,
    ) -> Activation:
        """Place an email order.

        domain accepts a string or an iterable of domain words; if an iterable is
        provided, it is joined with commas to leverage aggregator behavior.
        """
        if isinstance(domain, str):
            domain_param = domain
        else:
            domain_list = [d.strip() for d in domain if str(d).strip()]
            if not domain_list:
                raise DomainError("domain list is empty")
            domain_param = ",".join(domain_list)

        params: Dict[str, Any] = {"site": site, "domain": domain_param}
        if regex:
            params["regex"] = regex
        if subject:
            params["subject"] = subject

        resp = self._get("/email/order", params)
        data = self._ensure_json(resp)
        status = data.get("status")
        if status == "success":
            return Activation(id=str(data.get("id")), email=str(data.get("email")))
        if status == "error":
            value = str(data.get("value", ""))
            self._raise_for_api_error(value)
        raise UnexpectedAPIResponseError(f"Unexpected payload: {data!r}")

    def get_message_json(self, activation_id: Union[str, int]) -> Optional[str]:
        """Get message HTML via JSON response. Returns None if still waiting."""
        resp = self._get(
            "/email/getmessage",
            {"id": str(activation_id)},
        )
        # This endpoint (no preview) always returns JSON
        data = self._ensure_json(resp)
        status = data.get("status")
        if status == "success":
            return str(data.get("message") or "")
        if status == "error":
            value = str(data.get("value", ""))
            if value == "wait message":
                return None
            self._raise_for_api_error(value)
        raise UnexpectedAPIResponseError(f"Unexpected payload: {data!r}")

    def get_message_html(self, activation_id: Union[str, int]) -> Optional[str]:
        """Get message HTML directly (preview=1). Returns None if still waiting."""
        resp = self._get(
            "/email/getmessage",
            {"id": str(activation_id), "preview": 1},
        )
        # With preview=1, success returns raw HTML; errors are JSON
        ctype = resp.headers.get("content-type", "").lower()
        if "application/json" in ctype or resp.text.startswith("{"):
            data = self._ensure_json(resp)
            status = data.get("status")
            if status == "error":
                value = str(data.get("value", ""))
                if value == "wait message":
                    return None
                self._raise_for_api_error(value)
            if status == "success":  # Defensive: server might still wrap
                # Some servers return HTML in "message" even with preview=1
                return str(data.get("message") or "")
            raise UnexpectedAPIResponseError(f"Unexpected payload: {data!r}")
        # Otherwise, assume plain HTML body
        return resp.text

    def wait_for_message(
        self,
        activation_id: Union[str, int],
        *,
        preview: bool = True,
        timeout_seconds: float = 120.0,
        poll_interval_seconds: float = 2.0,
    ) -> str:
        """Poll for a message until it arrives or timeout; returns HTML string.

        If preview=True, the endpoint returns raw HTML on success which we return
        as-is. If preview=False, the message HTML is extracted from JSON.
        """
        deadline = time.monotonic() + timeout_seconds
        while True:
            if preview:
                html = self.get_message_html(activation_id)
            else:
                html = self.get_message_json(activation_id)
            if html:
                return html
            if time.monotonic() >= deadline:
                raise MessageWaitTimeoutError(
                    f"Timeout waiting for message for activation {activation_id}"
                )
            time.sleep(poll_interval_seconds)

    def reorder_by_id(self, activation_id: Union[str, int]) -> Activation:
        """Reorder email by activation ID."""
        resp = self._get("/email/reorder", {"id": str(activation_id)})
        data = self._ensure_json(resp)
        status = data.get("status")
        if status == "success":
            return Activation(id=str(data.get("id")), email=str(data.get("email")))
        if status == "error":
            value = str(data.get("value", ""))
            self._raise_for_api_error(value)
        raise UnexpectedAPIResponseError(f"Unexpected payload: {data!r}")

    def reorder_by_email(self, *, email: str, site: str) -> Activation:
        """Reorder email by email address and site."""
        resp = self._get("/email/reorder", {"email": email, "site": site})
        data = self._ensure_json(resp)
        status = data.get("status")
        if status == "success":
            return Activation(id=str(data.get("id")), email=str(data.get("email")))
        if status == "error":
            value = str(data.get("value", ""))
            self._raise_for_api_error(value)
        raise UnexpectedAPIResponseError(f"Unexpected payload: {data!r}")

    def cancel(self, activation_id: Union[str, int]) -> bool:
        """Cancel an activation. Returns True on success."""
        resp = self._get("/email/cancel", {"id": str(activation_id)})
        data = self._ensure_json(resp)
        status = data.get("status")
        if status == "success":
            return True
        if status == "error":
            value = str(data.get("value", ""))
            self._raise_for_api_error(value)
        raise UnexpectedAPIResponseError(f"Unexpected payload: {data!r}")
