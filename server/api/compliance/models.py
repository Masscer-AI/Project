from __future__ import annotations

import uuid

from django.contrib.auth.models import User
from django.db import models


class FolioStatus(models.TextChoices):
    OPEN = "open", "Open"
    AWAITING_DOCUMENTS = "awaiting_documents", "Awaiting documents"
    IN_REVIEW = "in_review", "In review"
    NEEDS_CORRECTION = "needs_correction", "Needs correction"
    PENDING_SIGNATURE = "pending_signature", "Pending signature"
    CLEARED = "cleared", "Cleared"
    REJECTED = "rejected", "Rejected"
    ARCHIVED = "archived", "Archived"


class FolioDocumentStatus(models.TextChoices):
    UPLOADED = "uploaded", "Uploaded"
    VALIDATED = "validated", "Validated"
    REJECTED = "rejected", "Rejected"
    EXPIRED = "expired", "Expired"
    SUPERSEDED = "superseded", "Superseded"


class FolioEventType(models.TextChoices):
    FOLIO_CREATED = "folio_created", "Folio created"
    FOLIO_STATUS_CHANGED = "folio_status_changed", "Folio status changed"
    DOCUMENT_UPLOADED = "document_uploaded", "Document uploaded"
    DOCUMENT_UPDATED = "document_updated", "Document updated"
    NOTES_UPDATED = "notes_updated", "Notes updated"


class ComplianceFolio(models.Model):
    """KYB expediente for one subject user in one organization."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "authenticate.Organization",
        on_delete=models.CASCADE,
        related_name="compliance_folios",
    )
    subject_user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="compliance_folios",
        help_text="Invited counterparty this expediente belongs to.",
    )
    status = models.CharField(
        max_length=32,
        choices=FolioStatus.choices,
        default=FolioStatus.OPEN,
        db_index=True,
    )
    notes = models.TextField(
        blank=True,
        default="",
        help_text="Working summary for the compliance agent (replaceable).",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Compliance folio"
        verbose_name_plural = "Compliance folios"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "subject_user"],
                name="unique_compliance_folio_per_org_user",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"]),
        ]
        ordering = ["-updated_at"]

    def __str__(self):
        return f"Folio({self.id}, {self.subject_user_id}, {self.status})"


class FolioDocument(models.Model):
    """One evidence file on a folio. Bytes live on MessageAttachment."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    folio = models.ForeignKey(
        ComplianceFolio,
        on_delete=models.CASCADE,
        related_name="documents",
    )
    attachment = models.OneToOneField(
        "messaging.MessageAttachment",
        on_delete=models.PROTECT,
        related_name="folio_document",
        help_text="Chat file that holds the uploaded bytes.",
    )
    document_kind = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Checklist type (e.g. ine, constancia_fiscal). Empty until classified.",
    )
    status = models.CharField(
        max_length=32,
        choices=FolioDocumentStatus.choices,
        default=FolioDocumentStatus.UPLOADED,
        db_index=True,
    )
    notes = models.TextField(
        blank=True,
        default="",
        help_text="Why rejected, what is missing, validation notes.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Folio document"
        verbose_name_plural = "Folio documents"
        indexes = [
            models.Index(fields=["folio", "status"]),
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"FolioDocument({self.id}, {self.document_kind or 'unspecified'}, {self.status})"


class FolioEvent(models.Model):
    """Append-only audit trail for a folio."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    folio = models.ForeignKey(
        ComplianceFolio,
        on_delete=models.CASCADE,
        related_name="events",
    )
    folio_document = models.ForeignKey(
        FolioDocument,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="events",
    )
    event_type = models.CharField(max_length=32, choices=FolioEventType.choices)
    payload = models.JSONField(blank=True, default=dict)
    actor = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="compliance_folio_events",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Folio event"
        verbose_name_plural = "Folio events"
        indexes = [
            models.Index(fields=["folio", "event_type"]),
        ]
        ordering = ["created_at"]

    def __str__(self):
        return f"FolioEvent({self.event_type}, {self.folio_id})"


class PLDPersonType(models.TextChoices):
    PERSONA_FISICA = "persona_fisica", "Persona fisica"
    PERSONA_MORAL = "persona_moral", "Persona moral"


class PLDRelationship(models.TextChoices):
    CLIENTE = "cliente", "Cliente"
    PROVEEDOR = "proveedor", "Proveedor"
    AMBOS = "ambos", "Cliente y proveedor"


class VulnerableActivity(models.TextChoices):
    ACTIVOS_VIRTUALES = "activos_virtuales", "Activos virtuales"
    MUTUO_PRESTAMO = "mutuo_prestamo", "Mutuo, prestamo o credito"
    INMUEBLES = "inmuebles", "Inmuebles"
    VEHICULOS = "vehiculos", "Vehiculos"
    DONATIVOS = "donativos", "Donativos"
    COMERCIO_EXTERIOR = "comercio_exterior", "Comercio exterior"
    OTHER = "other", "Otra"


class PLDExpedientStatus(models.TextChoices):
    DATA_COLLECTION = "data_collection", "Data collection"
    DOCUMENT_COLLECTION = "document_collection", "Document collection"
    CROSS_REFERENCE = "cross_reference", "Cross reference"
    WAITING_SIGN = "waiting_sign", "Waiting signature"
    SIGNED = "signed", "Signed"
    DELIVERED = "delivered", "Delivered"
    ACTION_REQUIRED = "action_required", "Action required"


class PLDEntity(models.Model):
    """Directory row: the organization itself or a cliente/proveedor."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "authenticate.Organization",
        on_delete=models.CASCADE,
        related_name="pld_entities",
    )
    person_type = models.CharField(max_length=32, choices=PLDPersonType.choices)
    relationship = models.CharField(
        max_length=32,
        choices=PLDRelationship.choices,
        null=True,
        blank=True,
        help_text="Null means this row is the organization itself.",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pld_entities",
    )
    email = models.EmailField(
        blank=True,
        default="",
        help_text="Contact email for expediente invitations. Empty for the org self-entity.",
    )
    ppe_screening_enabled = models.BooleanField(
        default=False,
        help_text="When true, screen the representative and beneficial owners as politically exposed persons.",
    )
    operations_requested = models.BooleanField(
        default=False,
        help_text="When true, the counterparty is asked to upload CFDI for this relationship.",
    )
    operations_skipped = models.BooleanField(
        default=False,
        help_text="The counterparty continued without uploading CFDI. Totals stay not analyzed.",
    )
    matrix_profile = models.ForeignKey(
        "PLDMatrixProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="entities",
        help_text="Risk matrix used to score this entity. Null uses the base matrix.",
    )
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "PLD entity"
        verbose_name_plural = "PLD entities"
        constraints = [
            models.UniqueConstraint(
                fields=["organization"],
                condition=models.Q(relationship__isnull=True),
                name="unique_pld_self_entity_per_org",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "relationship"]),
        ]
        ordering = ["-updated_at"]

    def clean(self):
        from django.core.exceptions import ValidationError

        from api.compliance.pld_metadata import normalize_pld_entity_metadata

        try:
            self.metadata = normalize_pld_entity_metadata(
                self.person_type, self.metadata
            )
        except ValueError as exc:
            raise ValidationError({"metadata": str(exc)}) from exc

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def current_expedient(self):
        return self.expedients.order_by("-version").first()

    def __str__(self):
        rel = self.relationship or "self"
        return f"PLDEntity({self.id}, {rel}, {self.person_type})"


def pld_expedient_packet_upload_to(instance, filename):
    import os

    ext = os.path.splitext(filename)[1].lower()[:12] or ".pdf"
    return f"pld_expedient_packets/{instance.id}/{uuid.uuid4()}{ext}"


PLD_CLOSED_STATUSES = (PLDExpedientStatus.SIGNED, PLDExpedientStatus.DELIVERED)


class PLDExpedient(models.Model):
    """PLD process instance for one entity in an organization."""

    class PrequalificationStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "authenticate.Organization",
        on_delete=models.CASCADE,
        related_name="pld_expedients",
    )
    entity = models.ForeignKey(
        PLDEntity,
        on_delete=models.CASCADE,
        related_name="expedients",
    )
    version = models.PositiveIntegerField(default=1)
    completed_at = models.DateTimeField(null=True, blank=True)
    entity_snapshot = models.JSONField(
        default=dict,
        blank=True,
        help_text="Entity data and matrix score frozen when the run finished.",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    vulnerable_activity = models.CharField(
        max_length=64,
        choices=VulnerableActivity.choices,
        blank=True,
        default="",
    )
    status = models.CharField(
        max_length=32,
        choices=PLDExpedientStatus.choices,
        default=PLDExpedientStatus.DATA_COLLECTION,
        db_index=True,
    )
    prequalification_status = models.CharField(
        max_length=16,
        choices=PrequalificationStatus.choices,
        blank=True,
        default="",
    )
    prequalification_payload = models.JSONField(default=dict, blank=True)
    prequalified_at = models.DateTimeField(null=True, blank=True)
    screening_status = models.CharField(
        max_length=16,
        choices=PrequalificationStatus.choices,
        blank=True,
        default="",
    )
    screening_payload = models.JSONField(default=dict, blank=True)
    screened_at = models.DateTimeField(null=True, blank=True)
    screening_reviews = models.JSONField(
        default=list,
        blank=True,
        help_text="Reviewer decisions on the list screening, oldest first.",
    )
    ppe_status = models.CharField(
        max_length=16,
        choices=PrequalificationStatus.choices,
        blank=True,
        default="",
    )
    ppe_payload = models.JSONField(default=dict, blank=True)
    ppe_screened_at = models.DateTimeField(null=True, blank=True)
    risk_status = models.CharField(
        max_length=16,
        choices=PrequalificationStatus.choices,
        blank=True,
        default="",
    )
    risk_payload = models.JSONField(default=dict, blank=True)
    risked_at = models.DateTimeField(null=True, blank=True)
    packet_file = models.FileField(
        upload_to=pld_expedient_packet_upload_to,
        blank=True,
        default="",
    )
    packet_generated_at = models.DateTimeField(null=True, blank=True)
    packet_generation_payload = models.JSONField(default=dict, blank=True)
    signed_packet = models.FileField(
        upload_to=pld_expedient_packet_upload_to,
        blank=True,
        default="",
    )
    signed_packet_xml = models.FileField(
        upload_to=pld_expedient_packet_upload_to,
        blank=True,
        default="",
    )
    signature_request = models.ForeignKey(
        "esign.SignatureRequest",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pld_expedients",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "PLD expedient"
        verbose_name_plural = "PLD expedients"
        constraints = [
            models.UniqueConstraint(
                fields=["entity", "version"],
                name="unique_pld_expedient_version_per_entity",
            ),
            models.UniqueConstraint(
                fields=["entity"],
                condition=~models.Q(status__in=PLD_CLOSED_STATUSES),
                name="unique_open_pld_expedient_per_entity",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"]),
        ]
        ordering = ["-updated_at"]

    def __str__(self):
        return f"PLDExpedient({self.id}, v{self.version}, {self.status})"


class PLDMatrixKind(models.TextChoices):
    WEIGHT = "weight", "Weight"
    ADJUSTMENT = "adjustment", "Adjustment"
    CUTOFF = "cutoff", "Cutoff"


class PLDMatrix(models.Model):
    slug = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=16, choices=PLDMatrixKind.choices)
    points = models.FloatField()

    class Meta:
        verbose_name = "PLD matrix"
        verbose_name_plural = "PLD matrix"
        ordering = ["kind", "slug"]

    def __str__(self):
        return f"{self.name} ({self.points})"


class PLDMatrixProfile(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "authenticate.Organization",
        on_delete=models.CASCADE,
        related_name="pld_matrix_profiles",
    )
    name = models.CharField(max_length=120)
    is_default = models.BooleanField(default=False)
    points = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "PLD matrix profile"
        verbose_name_plural = "PLD matrix profiles"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"],
                name="unique_pld_matrix_profile_name_per_org",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.organization_id})"


def pld_expedient_document_upload_to(instance, filename):
    import os

    ext = os.path.splitext(filename)[1].lower()[:12]
    return f"pld_expedient_documents/{instance.expedient_id}/{uuid.uuid4()}{ext}"


class PLDExpedientDocument(models.Model):
    """Invitee-uploaded copy for one checklist slot on an expedient."""

    class ExtractionStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    expedient = models.ForeignKey(
        PLDExpedient,
        on_delete=models.CASCADE,
        related_name="documents",
    )
    slot_key = models.CharField(max_length=64)
    document_kind = models.CharField(max_length=64)
    file = models.FileField(upload_to=pld_expedient_document_upload_to)
    original_filename = models.CharField(max_length=255, blank=True, default="")
    content_type = models.CharField(max_length=128, blank=True, default="")
    file_size = models.PositiveIntegerField(default=0)
    file_sha256 = models.CharField(max_length=64, blank=True, default="")
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pld_expedient_documents",
    )
    extraction_status = models.CharField(
        max_length=16,
        choices=ExtractionStatus.choices,
        blank=True,
        default="",
    )
    extracted_at = models.DateTimeField(null=True, blank=True)
    extracted_payload = models.JSONField(default=dict, blank=True)
    extraction_error = models.CharField(max_length=500, blank=True, default="")
    curp_check = models.JSONField(default=dict, blank=True)
    ine_check = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "PLD expedient document"
        verbose_name_plural = "PLD expedient documents"
        constraints = [
            models.UniqueConstraint(
                fields=["expedient", "slot_key"],
                name="unique_pld_document_slot_per_expedient",
            ),
        ]
        indexes = [
            models.Index(
                fields=["expedient", "document_kind"],
                name="compliance__expedie_doc_idx",
            ),
        ]
        ordering = ["slot_key"]

    def __str__(self):
        return f"PLDExpedientDocument({self.slot_key}, {self.expedient_id})"


class PLDClarificationRequest(models.Model):
    """Invitee-facing question from identification or list-screening review."""

    class Stage(models.TextChoices):
        IDENTIFICATION = "identification", "Identification"
        SCREENING = "screening", "Screening"

    class AnswerType(models.TextChoices):
        TEXT = "text", "Text"
        DOCUMENT = "document", "Document"
        EITHER = "either", "Text or document"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ANSWERED = "answered", "Answered"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    expedient = models.ForeignKey(
        PLDExpedient,
        on_delete=models.CASCADE,
        related_name="clarification_requests",
    )
    stage = models.CharField(max_length=16, choices=Stage.choices, db_index=True)
    prompt = models.CharField(max_length=400)
    answer_type = models.CharField(
        max_length=16,
        choices=AnswerType.choices,
        default=AnswerType.TEXT,
    )
    target = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.OPEN,
        db_index=True,
    )
    text_answer = models.TextField(blank=True, default="")
    answered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "PLD clarification request"
        verbose_name_plural = "PLD clarification requests"
        ordering = ["created_at"]
        indexes = [
            models.Index(
                fields=["expedient", "stage", "status"],
                name="compliance__expedie_f67682_idx",
            ),
        ]

    def __str__(self):
        return f"PLDClarificationRequest({self.stage}, {self.status})"

    @property
    def slot_key(self) -> str:
        return f"clarify:{self.id}"


class PLDInvite(models.Model):
    """Invite a counterparty to complete a PLD expediente (not an org membership)."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        CANCELLED = "cancelled", "Cancelled"
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "authenticate.Organization",
        on_delete=models.CASCADE,
        related_name="pld_invites",
    )
    entity = models.ForeignKey(
        PLDEntity,
        on_delete=models.CASCADE,
        related_name="invites",
    )
    email = models.EmailField()
    invited_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="pld_invites_sent",
    )
    token_hash = models.CharField(max_length=64, unique=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    invite_expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="accepted_pld_invites",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "PLD invite"
        verbose_name_plural = "PLD invites"
        constraints = [
            models.UniqueConstraint(
                fields=["entity"],
                condition=models.Q(status="pending"),
                name="unique_pending_pld_invite_per_entity",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["email", "status"]),
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"PLDInvite<{self.email}>@{self.entity_id} ({self.status})"

    @staticmethod
    def generate_raw_token() -> str:
        import secrets

        return secrets.token_urlsafe(48)

    @classmethod
    def lookup_by_raw_token(cls, raw_token: str):
        if not raw_token:
            return None
        from api.authenticate.models import hash_organization_invite_token

        digest = hash_organization_invite_token(raw_token.strip())
        return (
            cls.objects.filter(token_hash=digest)
            .select_related("organization", "entity")
            .first()
        )

    def is_invite_expired(self, now=None):
        from django.utils import timezone

        now = now or timezone.now()
        return self.invite_expires_at <= now

    def mark_expired_if_needed(self, now=None):
        from django.utils import timezone

        now = now or timezone.now()
        if self.status == self.Status.PENDING and self.invite_expires_at <= now:
            self.status = self.Status.EXPIRED
            self.save(update_fields=["status", "updated_at"])
            return True
        return False


def pld_cfdi_batch_upload_to(instance, filename):
    import os

    ext = os.path.splitext(filename)[1].lower()[:8]
    if ext not in {".xml", ".zip"}:
        ext = ".bin"
    return f"pld_cfdi_batches/{instance.id}/{uuid.uuid4()}{ext}"


class PLDCfdiBatch(models.Model):
    """One XML or ZIP upload of CFDI for a counterparty relationship."""

    class Source(models.TextChoices):
        ORG = "org", "Organization"
        COUNTERPARTY = "counterparty", "Counterparty"

    class Status(models.TextChoices):
        RECEIVED = "received", "Received"
        PROCESSING = "processing", "Processing"
        PUBLISHED = "published", "Published"
        PARTIAL = "partial", "Partial"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "authenticate.Organization",
        on_delete=models.CASCADE,
        related_name="pld_cfdi_batches",
    )
    entity = models.ForeignKey(
        PLDEntity,
        on_delete=models.CASCADE,
        related_name="cfdi_batches",
    )
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pld_cfdi_batches",
    )
    source = models.CharField(max_length=16, choices=Source.choices)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.RECEIVED,
        db_index=True,
    )
    file = models.FileField(upload_to=pld_cfdi_batch_upload_to)
    original_filename = models.CharField(max_length=255, blank=True, default="")
    period_start = models.DateField(null=True, blank=True)
    period_end = models.DateField(null=True, blank=True)
    accepted_count = models.PositiveIntegerField(default=0)
    duplicate_count = models.PositiveIntegerField(default=0)
    conflict_count = models.PositiveIntegerField(default=0)
    rejected_count = models.PositiveIntegerField(default=0)
    out_of_scope_count = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "PLD CFDI batch"
        verbose_name_plural = "PLD CFDI batches"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "entity", "-created_at"]),
        ]

    def __str__(self):
        return f"PLDCfdiBatch({self.status}, {self.entity_id})"


class PLDCfdiVoucher(models.Model):
    """One CFDI kept for the organization. The same UUID is stored once."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "authenticate.Organization",
        on_delete=models.CASCADE,
        related_name="pld_cfdi_vouchers",
    )
    entity = models.ForeignKey(
        PLDEntity,
        on_delete=models.CASCADE,
        related_name="cfdi_vouchers",
    )
    batch = models.ForeignKey(
        PLDCfdiBatch,
        on_delete=models.CASCADE,
        related_name="vouchers",
    )
    uuid = models.CharField(max_length=36)
    voucher_type = models.CharField(max_length=8)
    issued_at = models.DateTimeField(null=True, blank=True)
    currency = models.CharField(max_length=8, blank=True, default="")
    subtotal = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    payment_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    issuer_rfc = models.CharField(max_length=13, blank=True, default="")
    issuer_name = models.CharField(max_length=300, blank=True, default="")
    receiver_rfc = models.CharField(max_length=13, blank=True, default="")
    receiver_name = models.CharField(max_length=300, blank=True, default="")
    concept_base = models.DecimalField(
        max_digits=18, decimal_places=2, null=True, blank=True
    )
    transferred_tax = models.DecimalField(
        max_digits=18, decimal_places=2, null=True, blank=True
    )
    forma_pago = models.CharField(max_length=8, blank=True, default="")
    metodo_pago = models.CharField(max_length=8, blank=True, default="")
    exchange_rate = models.DecimalField(
        max_digits=18, decimal_places=6, null=True, blank=True
    )
    payment_applications = models.JSONField(default=list, blank=True)
    conflict = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "PLD CFDI voucher"
        verbose_name_plural = "PLD CFDI vouchers"
        ordering = ["-issued_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "uuid"],
                name="unique_pld_cfdi_voucher_per_org_uuid",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "entity", "issued_at"]),
        ]

    def __str__(self):
        return f"PLDCfdiVoucher({self.uuid}, {self.voucher_type})"


def pld_act_evidence_upload_to(instance, filename):
    import os

    ext = os.path.splitext(filename)[1].lower()[:12] or ".bin"
    return f"pld_act_evidence/{instance.act_id}/{uuid.uuid4()}{ext}"


class PLDAct(models.Model):
    """One vulnerable act. Invoices and payments hang off it and are not added to it."""

    class Activity(models.TextChoices):
        GAMES = "I", "Juegos con apuesta, concursos y sorteos"
        CREDIT_CARDS = "II-a", "Tarjetas de servicios o de crédito, gasto mensual"
        PREPAID_CARDS = "II-b", "Tarjetas prepagadas"
        STORED_VALUE = "II-c", "Instrumentos de almacenamiento de valor monetario"
        TRAVELERS_CHECKS = "III", "Cheques de viajero"
        LOANS = "IV", "Mutuo, préstamos o créditos"
        REAL_ESTATE = "V", "Inmuebles"
        REAL_ESTATE_DEVELOPMENT = "V-Bis", "Recursos para un desarrollo inmobiliario"
        PRECIOUS_GOODS = "VI", "Metales preciosos, piedras preciosas, joyas o relojes"
        ART = "VII", "Obras de arte"
        VEHICLES = "VIII", "Comercialización de vehículos"
        ARMORING = "IX", "Blindaje de vehículos o inmuebles"
        VALUES_TRANSPORT = "X", "Traslado o custodia de dinero o valores"
        PROFESSIONAL_SERVICES = "XI", "Servicios profesionales independientes"
        NOTARY_REAL_ESTATE = "XII-A-a", "Fe pública: derechos reales sobre inmuebles"
        NOTARY_TRUSTS = "XII-A-d", "Fe pública: fideicomisos traslativos o de garantía"
        BROKER_APPRAISALS = "XII-B-a", "Correduría: avalúos"
        NOTARY_OTHER = "XII", "Fe pública: otros actos que siempre se avisan"
        DONATIONS = "XIII", "Donativos a asociaciones sin fines de lucro"
        CUSTOMS_JEWELRY = "XIV-d", "Comercio exterior: joyas, relojes y metales, por pieza"
        CUSTOMS_ART = "XIV-e", "Comercio exterior: obras de arte, por pieza"
        CUSTOMS_OTHER = "XIV", "Comercio exterior: otras mercancías listadas"
        RENT = "XV", "Uso o goce de inmuebles"
        VIRTUAL_ASSETS = "XVI", "Activos virtuales, por operación"

    class Instrument(models.TextChoices):
        SPEI = "spei", "SPEI"
        CASH = "cash", "Efectivo"
        OTHER = "other", "Otro"
        UNKNOWN = "unknown", "Sin instrumento"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "authenticate.Organization",
        on_delete=models.CASCADE,
        related_name="pld_acts",
    )
    entity = models.ForeignKey(
        PLDEntity,
        on_delete=models.CASCADE,
        related_name="acts",
    )
    voucher = models.ForeignKey(
        PLDCfdiVoucher,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="acts",
    )
    activity = models.CharField(max_length=8, choices=Activity.choices)
    legal_date = models.DateField()
    base_mxn = models.DecimalField(
        max_digits=18, decimal_places=2, null=True, blank=True
    )
    vat_mxn = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    instrument = models.CharField(
        max_length=16,
        choices=Instrument.choices,
        default=Instrument.UNKNOWN,
    )
    note = models.CharField(max_length=300, blank=True, default="")
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pld_acts",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "PLD act"
        verbose_name_plural = "PLD acts"
        ordering = ["legal_date", "created_at"]
        indexes = [
            models.Index(fields=["organization", "entity", "legal_date"]),
        ]

    def __str__(self):
        return f"PLDAct({self.activity}, {self.legal_date})"


class PLDActEvidence(models.Model):
    class Kind(models.TextChoices):
        CONTRACT = "contract", "Contrato"
        XML = "xml", "XML"
        TRANSFER = "transfer", "Comprobante de transferencia"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    act = models.ForeignKey(PLDAct, on_delete=models.CASCADE, related_name="evidence")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    file = models.FileField(upload_to=pld_act_evidence_upload_to)
    original_filename = models.CharField(max_length=255, blank=True, default="")
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pld_act_evidence",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "PLD act evidence"
        ordering = ["created_at"]


class PLDBankMovement(models.Model):
    class Direction(models.TextChoices):
        CREDIT = "credit", "Abono"
        DEBIT = "debit", "Cargo"

    class MatchStatus(models.TextChoices):
        UNMATCHED = "unmatched", "Sin coincidencia"
        AMBIGUOUS = "ambiguous", "Varias coincidencias"
        PROPOSED = "proposed", "Propuesta"
        CONFIRMED = "confirmed", "Confirmada"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "authenticate.Organization",
        on_delete=models.CASCADE,
        related_name="pld_bank_movements",
    )
    entity = models.ForeignKey(
        PLDEntity,
        on_delete=models.CASCADE,
        related_name="bank_movements",
    )
    booked_on = models.DateField()
    direction = models.CharField(max_length=8, choices=Direction.choices)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=8, default="MXN")
    reference = models.CharField(max_length=120, blank=True, default="")
    match_status = models.CharField(
        max_length=16,
        choices=MatchStatus.choices,
        default=MatchStatus.UNMATCHED,
    )
    voucher = models.ForeignKey(
        PLDCfdiVoucher,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bank_movements",
    )
    act = models.ForeignKey(
        PLDAct,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bank_movements",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "PLD bank movement"
        ordering = ["booked_on", "created_at"]
        indexes = [
            models.Index(fields=["organization", "entity", "booked_on"]),
        ]


class PLDTransactionalProfile(models.Model):
    entity = models.OneToOneField(
        PLDEntity,
        on_delete=models.CASCADE,
        related_name="transactional_profile",
    )
    declared_monthly_mxn = models.DecimalField(
        max_digits=18, decimal_places=2, null=True, blank=True
    )
    updated_at = models.DateTimeField(auto_now=True)


class PLDThresholdReview(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "authenticate.Organization",
        on_delete=models.CASCADE,
        related_name="pld_threshold_reviews",
    )
    entity = models.ForeignKey(
        PLDEntity,
        on_delete=models.CASCADE,
        related_name="threshold_reviews",
    )
    act = models.ForeignKey(
        PLDAct,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="reviews",
    )
    finding_code = models.CharField(max_length=40)
    note = models.CharField(max_length=500, blank=True, default="")
    catalog_version = models.CharField(max_length=40)
    reviewer = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pld_threshold_reviews",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class WatchlistListSlug(models.TextChoices):
    ONU_CSNU = "onu_csnu", "ONU CSNU consolidated"
    SAT_69B = "sat_69b", "SAT Art. 69-B complete"
    SAT_69B_BIS = "sat_69b_bis", "SAT Art. 69-B Bis complete"
    SAT_69_FIRMES = "sat_69_firmes", "SAT Art. 69 firmes"
    SAT_69_NO_LOCALIZADOS = "sat_69_no_localizados", "SAT Art. 69 no localizados"
    SAT_69_EXIGIBLES = "sat_69_exigibles", "SAT Art. 69 exigibles"
    SAT_69_SENTENCIAS = "sat_69_sentencias", "SAT Art. 69 sentencias"
    SAT_69_CSD = "sat_69_csd", "SAT Art. 69 CSD sin efectos"
    SAT_69_CANCELADOS = "sat_69_cancelados", "SAT Art. 69 cancelados"
    SAT_69_ENTES = "sat_69_entes", "SAT Art. 69 entes omisos"
    OFAC_SDN = "ofac_sdn", "OFAC SDN"
    OFAC_CONS = "ofac_cons", "OFAC consolidated non-SDN"
    UK_UKSL = "uk_uksl", "UK sanctions list"
    EU_FSF = "eu_fsf", "EU financial sanctions"
    CA_SEMA = "ca_sema", "Canada SEMA"
    MX_49BIS = "mx_49bis", "DOF art. 49 Bis"
    FATF_HIGH = "fatf_high", "FATF call for action"
    FATF_GREY = "fatf_grey", "FATF increased monitoring"
    EU_AML = "eu_aml", "EU high-risk third countries"
    EU_TAX = "eu_tax", "EU non-cooperative tax jurisdictions"
    US_FINCEN = "us_fincen", "FinCEN special measures"
    US_FTO = "us_fto", "US foreign terrorist organizations"
    MX_UIF = "mx_uif", "UIF press"
    EU_MAP = "eu_map", "EU sanctions map"
    MX_LPB = "mx_lpb", "Lista de personas bloqueadas"
    INTERPOL_RN = "interpol_rn", "Interpol red notices"
    MX_PEP = "mx_pep", "Mexican PEPs"
    MX_SABG = "mx_sabg", "SABG sanctioned suppliers"
    PL_MSWIA = "pl_mswia", "Poland national sanctions"


class WatchlistRecordType(models.TextChoices):
    INDIVIDUAL = "individual", "Individual"
    ENTITY = "entity", "Entity"


class WatchlistSnapshotStatus(models.TextChoices):
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"
    NEEDS_DOWNLOAD = "needs_download", "Needs download"


class WatchlistSnapshot(models.Model):
    """One ingested version of an official watchlist file."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    list_slug = models.CharField(
        max_length=32,
        choices=WatchlistListSlug.choices,
        db_index=True,
    )
    source_url = models.URLField(max_length=512)
    file_sha256 = models.CharField(max_length=64, db_index=True)
    content_length = models.PositiveIntegerField(default=0)
    date_generated = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Source dateGenerated (or equivalent) from the list file.",
    )
    status = models.CharField(
        max_length=16,
        choices=WatchlistSnapshotStatus.choices,
        default=WatchlistSnapshotStatus.SUCCEEDED,
    )
    is_current = models.BooleanField(default=False, db_index=True)
    record_count = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True, default="")
    ingested_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Watchlist snapshot"
        verbose_name_plural = "Watchlist snapshots"
        ordering = ["-ingested_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["list_slug"],
                condition=models.Q(is_current=True),
                name="unique_current_watchlist_snapshot_per_list",
            ),
        ]
        indexes = [
            models.Index(fields=["list_slug", "-ingested_at"]),
        ]

    def __str__(self):
        current = "current" if self.is_current else "historic"
        return f"WatchlistSnapshot<{self.list_slug} {self.file_sha256[:12]} {current}>"


class WatchlistRecord(models.Model):
    """One designated individual or entity from a watchlist snapshot."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    snapshot = models.ForeignKey(
        WatchlistSnapshot,
        on_delete=models.CASCADE,
        related_name="records",
    )
    record_type = models.CharField(
        max_length=16,
        choices=WatchlistRecordType.choices,
        db_index=True,
    )
    reference_number = models.CharField(max_length=64, db_index=True)
    data_id = models.CharField(max_length=32, blank=True, default="")
    primary_name = models.CharField(max_length=512, blank=True, default="")
    listed_on = models.CharField(max_length=32, blank=True, default="")
    names = models.JSONField(default=list, blank=True)
    dates_of_birth = models.JSONField(default=list, blank=True)
    document_numbers = models.JSONField(default=list, blank=True)
    nationalities = models.JSONField(default=list, blank=True)
    search_document = models.TextField(
        blank=True,
        default="",
        help_text="Folded searchable blob of names, aliases, IDs, and notes.",
    )
    raw = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "Watchlist record"
        verbose_name_plural = "Watchlist records"
        ordering = ["reference_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["snapshot", "reference_number"],
                name="unique_watchlist_record_per_snapshot_ref",
            ),
        ]
        indexes = [
            models.Index(fields=["snapshot", "record_type"]),
        ]

    def __str__(self):
        return f"WatchlistRecord<{self.reference_number} {self.primary_name}>"
