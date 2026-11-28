import uuid
from typing import Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import WorkflowCheckpoint
from app.workflow.state import ClaimWorkflowState

class WorkflowCheckpointer:
    @staticmethod
    async def persist_checkpoint(
        db: AsyncSession,
        state: ClaimWorkflowState,
        node_name: str,
        status: str = "completed",
        latency_ms: int = 0,
        token_usage: Optional[Dict[str, Any]] = None,
    ) -> WorkflowCheckpoint:
        """Persist a tenant-scoped checkpoint at each workflow step."""
        checkpoint = WorkflowCheckpoint(
            checkpoint_id=f"chk_{uuid.uuid4().hex[:12]}",
            tenant_id=state.tenant_id,
            run_id=state.run_id,
            claim_id=state.claim_id,
            claim_version=state.claim_version,
            node_name=node_name,
            step_index=state.step_index,
            status=status,
            state_json=state.model_dump(),
            retry_count=state.retry_counts.get(node_name, 0),
            latency_ms=latency_ms,
            token_usage=token_usage or {"prompt_tokens": 0, "completion_tokens": 0},
        )
        db.add(checkpoint)
        await db.commit()
        return checkpoint
