"""Service layer of the gate module: use cases and business logic."""

from cursora_api.modules.gate.schemas import GateVerdict
from cursora_api.modules.sessions.models import SessionState
from cursora_api.modules.sessions.service import SessionService
from cursora_api.modules.tenant.service import TenantService


class GateService:
    def __init__(self, sessions: SessionService, tenant: TenantService) -> None:
        self._sessions = sessions
        self._tenant = tenant

    async def check(self, session_id: str | None, site_key: str | None) -> GateVerdict:
        """The verdict for a request to a protected route (MVP decisions, D3).

        A missing, unknown or expired session, one of another site, and an unknown site key all
        read as ``UNVERIFIED``, like a session that is still ``new``: the visitor starts over.
        """
        if not site_key:
            return GateVerdict.UNVERIFIED
        site = await self._tenant.find_by_site_key(site_key)
        if site is None:
            return GateVerdict.UNVERIFIED
        session = await self._sessions.get_live(session_id, site.id)
        if session is None:
            return GateVerdict.UNVERIFIED
        match session.state:
            case SessionState.VERIFIED:
                return GateVerdict.PASS
            case SessionState.BLOCKED:
                return GateVerdict.BLOCKED
            case _:
                return GateVerdict.UNVERIFIED
