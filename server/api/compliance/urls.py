from django.urls import path

from api.compliance.cfdi.views import (
    MyPLDCfdiBatchView,
    PLDEntityCfdiBatchView,
    PLDEntityCfdiOperationsView,
)
from api.compliance.views import (
    MyPLDExpedientDetailView,
    MyPLDExpedientDocumentDetailView,
    MyPLDExpedientDocumentView,
    MyPLDExpedientPacketView,
    MyPLDExpedientView,
    PLDEntityBundleView,
    PLDEntityDetailView,
    PLDEntityDocumentDownloadView,
    PLDEntityExpedientListView,
    PLDEntityInviteView,
    PLDScreeningApprovalView,
    PLDEntityListView,
    PLDEntityPacketView,
    PLDInviteAcceptView,
    PLDInvitePublicView,
    PLDMatrixProfileDetailView,
    PLDMatrixView,
    PLDOrganizationBundleView,
    PLDStartProcessView,
    PostalCodeLookupView,
    WatchlistCatalogView,
    WatchlistRecordsView,
    WatchlistSearchView,
    WatchlistUploadView,
)

app_name = "compliance"

urlpatterns = [
    path("entities/", PLDEntityListView.as_view(), name="pld_entity_list"),
    path(
        "entities/<uuid:entity_id>/",
        PLDEntityDetailView.as_view(),
        name="pld_entity_detail",
    ),
    path(
        "entities/<uuid:entity_id>/invite/",
        PLDEntityInviteView.as_view(),
        name="pld_entity_invite",
    ),
    path(
        "entities/<uuid:entity_id>/cfdi-operations/",
        PLDEntityCfdiOperationsView.as_view(),
        name="pld_entity_cfdi_operations",
    ),
    path(
        "entities/<uuid:entity_id>/cfdi-batches/",
        PLDEntityCfdiBatchView.as_view(),
        name="pld_entity_cfdi_batches",
    ),
    path(
        "entities/<uuid:entity_id>/documents/<uuid:document_id>/",
        PLDEntityDocumentDownloadView.as_view(),
        name="pld_entity_document_download",
    ),
    path(
        "entities/<uuid:entity_id>/packet/",
        PLDEntityPacketView.as_view(),
        name="pld_entity_packet",
    ),
    path(
        "entities/<uuid:entity_id>/bundle/",
        PLDEntityBundleView.as_view(),
        name="pld_entity_bundle",
    ),
    path(
        "entities/<uuid:entity_id>/expedients/",
        PLDEntityExpedientListView.as_view(),
        name="pld_entity_expedients",
    ),
    path(
        "entities/<uuid:entity_id>/expedients/<uuid:expedient_id>/packet/",
        PLDEntityPacketView.as_view(),
        name="pld_entity_expedient_packet",
    ),
    path(
        "entities/<uuid:entity_id>/expedients/<uuid:expedient_id>/bundle/",
        PLDEntityBundleView.as_view(),
        name="pld_entity_expedient_bundle",
    ),
    path("bundle/", PLDOrganizationBundleView.as_view(), name="pld_organization_bundle"),
    path("matrix/", PLDMatrixView.as_view(), name="pld_matrix"),
    path("watchlists/", WatchlistCatalogView.as_view(), name="watchlist_catalog"),
    path("watchlists/upload/", WatchlistUploadView.as_view(), name="watchlist_upload"),
    path(
        "watchlists/search/",
        WatchlistSearchView.as_view(),
        name="watchlist_search",
    ),
    path(
        "watchlists/<slug:list_slug>/records/",
        WatchlistRecordsView.as_view(),
        name="watchlist_records",
    ),
    path(
        "matrix/profiles/<uuid:profile_id>/",
        PLDMatrixProfileDetailView.as_view(),
        name="pld_matrix_profile_detail",
    ),
    path(
        "entities/<uuid:entity_id>/screening-approval/",
        PLDScreeningApprovalView.as_view(),
        name="pld_screening_approval",
    ),
    path("invites/public/", PLDInvitePublicView.as_view(), name="pld_invite_public"),
    path("start-process/", PLDStartProcessView.as_view(), name="pld_start_process"),
    path("invites/accept/", PLDInviteAcceptView.as_view(), name="pld_invite_accept"),
    path(
        "postal-lookup/",
        PostalCodeLookupView.as_view(),
        name="postal_code_lookup",
    ),
    path("my-expedients/", MyPLDExpedientView.as_view(), name="my_pld_expedients"),
    path(
        "my-expedients/<uuid:entity_id>/",
        MyPLDExpedientDetailView.as_view(),
        name="my_pld_expedient_detail",
    ),
    path(
        "my-expedients/<uuid:entity_id>/packet/",
        MyPLDExpedientPacketView.as_view(),
        name="my_pld_expedient_packet",
    ),
    path(
        "my-expedients/<uuid:entity_id>/expedients/<uuid:expedient_id>/packet/",
        MyPLDExpedientPacketView.as_view(),
        name="my_pld_expedient_run_packet",
    ),
    path(
        "my-expedients/<uuid:entity_id>/documents/",
        MyPLDExpedientDocumentView.as_view(),
        name="my_pld_expedient_documents",
    ),
    path(
        "my-expedients/<uuid:entity_id>/cfdi-batches/",
        MyPLDCfdiBatchView.as_view(),
        name="my_pld_cfdi_batches",
    ),
    path(
        "my-expedients/<uuid:entity_id>/documents/<uuid:document_id>/",
        MyPLDExpedientDocumentDetailView.as_view(),
        name="my_pld_expedient_document_detail",
    ),
]
