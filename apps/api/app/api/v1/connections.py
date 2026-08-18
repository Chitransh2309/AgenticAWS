import secrets
import uuid
from datetime import datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.aws import sts_service
from app.core.config import settings
from app.core.deps import get_current_user, get_db
from app.db.models.aws_account import AwsAccount
from app.db.models.user import User
from app.schemas.connections import (
    ConnectionCreateRequest,
    ConnectionCreateResponse,
    ConnectionResponse,
    ConnectionUpdateRequest,
    ConnectionVerifyRequest,
)

router = APIRouter(prefix="/connections", tags=["connections"])


def _get_owned_connection(db: Session, connection_id: uuid.UUID, user: User) -> AwsAccount:
    account = db.get(AwsAccount, connection_id)
    if account is None or account.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Connection not found")
    return account


@router.post("", response_model=ConnectionCreateResponse, status_code=status.HTTP_201_CREATED)
def create_connection(
    payload: ConnectionCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConnectionCreateResponse:
    external_id = secrets.token_urlsafe(32)
    account = AwsAccount(
        id=uuid.uuid4(),
        user_id=current_user.id,
        alias=payload.alias,
        region_default=payload.region_default,
        status="pending_setup",
        created_via="cloudformation",
    )
    account.external_id_encrypted = external_id
    db.add(account)
    db.commit()
    db.refresh(account)

    params = urlencode(
        {
            "stackName": f"agentic-aws-{payload.alias}",
            "templateURL": settings.CFN_TEMPLATE_URL,
            "param_ExternalId": external_id,
            "param_TrustedAccountId": settings.BACKEND_AWS_ACCOUNT_ID,
        }
    )
    cfn_launch_url = (
        f"https://console.aws.amazon.com/cloudformation/home"
        f"?region={payload.region_default}#/stacks/quickcreate?{params}"
    )

    return ConnectionCreateResponse(
        id=account.id,
        external_id=external_id,
        cfn_launch_url=cfn_launch_url,
        manual_arn_note=(
            "Alternatively, deploy infra/cloudformation/iam-role-template.yaml yourself "
            f"with ExternalId={external_id} and paste the resulting Role ARN into "
            f"POST /connections/{account.id}/verify."
        ),
    )


@router.get("", response_model=list[ConnectionResponse])
def list_connections(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[AwsAccount]:
    return db.query(AwsAccount).filter(AwsAccount.user_id == current_user.id).all()


@router.get("/{connection_id}", response_model=ConnectionResponse)
def get_connection(
    connection_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AwsAccount:
    return _get_owned_connection(db, connection_id, current_user)


@router.patch("/{connection_id}", response_model=ConnectionResponse)
def update_connection(
    connection_id: uuid.UUID,
    payload: ConnectionUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AwsAccount:
    account = _get_owned_connection(db, connection_id, current_user)
    if payload.alias is not None:
        account.alias = payload.alias
    if payload.region_default is not None:
        account.region_default = payload.region_default
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


@router.post("/{connection_id}/verify", response_model=ConnectionResponse)
def verify_connection(
    connection_id: uuid.UUID,
    payload: ConnectionVerifyRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AwsAccount:
    account = _get_owned_connection(db, connection_id, current_user)
    external_id = account.external_id_encrypted  # decrypted transparently by EncryptedString

    try:
        result = sts_service.verify_connection(payload.role_arn, external_id, account.region_default)
    except sts_service.ConnectionVerificationError as exc:
        account.status = "error"
        account.last_error = exc.message
        db.add(account)
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, exc.message) from exc

    account.role_arn_encrypted = payload.role_arn
    account.aws_account_id = result["aws_account_id"]
    account.status = "verified"
    account.last_verified_at = datetime.utcnow()
    account.last_error = None
    db.add(account)
    db.commit()
    db.refresh(account)

    sts_service.cache_credentials(account.id, result["credentials"])

    return account


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_connection(
    connection_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    account = _get_owned_connection(db, connection_id, current_user)
    db.delete(account)
    db.commit()
