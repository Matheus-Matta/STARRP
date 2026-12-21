from starrp.views import cosmos, imports, modules


def register(router):
    router.register("cosmos/conversations", cosmos.CosmosConversationViewSet, basename="cosmos-conversations")
    router.register("cosmos/findings", cosmos.CosmosFindingViewSet, basename="cosmos-findings")
    router.register("cosmos/tasks", cosmos.CosmosTaskViewSet, basename="cosmos-tasks")
    router.register("audit-logs", modules.AuditLogViewSet, basename="audit-logs")
    router.register("notifications", modules.NotificationViewSet, basename="notifications")
    router.register("imports", imports.ImportJobViewSet, basename="imports")
    router.register("export-presets", imports.ExportPresetViewSet, basename="export-presets")
    router.register("sync/nodes", modules.SyncNodeViewSet, basename="sync-nodes")
    router.register("sync/events", modules.SyncEventViewSet, basename="sync-events")
    router.register("sync/runs", modules.SyncRunViewSet, basename="sync-runs")
    router.register("sync/conflicts", modules.SyncConflictViewSet, basename="sync-conflicts")
