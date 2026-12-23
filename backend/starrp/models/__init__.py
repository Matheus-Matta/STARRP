"""Todas as models do Starrp, organizadas por domínio (um arquivo por assunto).

Importe sempre daqui: `from starrp.models import Sale`.
"""
from starrp.models.platform import (  # noqa: F401
    MasterAction,
    Module,
    Plan,
    PublicApiKey,
    PublicLead,
    Account,
    Subscription,
    SystemSetting,
    Integration,
    IntegrationWebhookEvent,
)
from starrp.models.company import (  # noqa: F401
    Store,
    Terminal,
)
from starrp.models.users import (  # noqa: F401
    Permission,
    Role,
    UserProfile,
    PasswordResetRequest,
    FirstAccessState,
)
from starrp.models.media import (  # noqa: F401
    Image,
    ProductImage,
)
from starrp.models.catalog import (  # noqa: F401
    Unit,
    Category,
    Brand,
    Product,
    ServiceRule,
    KitComponent,
    SupplierProduct,
)
from starrp.models.variants import (  # noqa: F401
    Attribute,
    AttributeValue,
    ProductVariant,
    VariantValue,
    ProductBarcode,
)
from starrp.models.volumes import (  # noqa: F401
    ProductVolume,
)
from starrp.models.tags import (  # noqa: F401
    Tag,
)
from starrp.models.rules import LogisticsRule, SharedRule, StockRule, StoreRule  # noqa: F401
from starrp.models.logistics import (  # noqa: F401
    FreightTable,
    FreightZipRange,
    ZipCoordinate,
    ZipDistance,
)
from starrp.models.metafields import MetafieldDefinition  # noqa: F401
from starrp.models.partners import (  # noqa: F401
    PersonType,
    CustomerGroup,
    Customer,
    CustomerAddress,
    Supplier,
)
from starrp.models.promotions import (  # noqa: F401
    DiscountTable,
    Promotion,
    PromotionProduct,
    Coupon,
    CouponRedemption,
)
from starrp.models.sales import (  # noqa: F401
    SaleChannel,
    PaymentStatus,
    FulfillmentStatus,
    OverallStatus,
    Sale,
    SaleItem,
    Commission,
    SaleAddress,
)
from starrp.models.returns import (  # noqa: F401
    SaleReturn,
    SaleReturnItem,
    CustomerCredit,
)
from starrp.models.payments import (  # noqa: F401
    PaymentMethod,
    Payment,
)
from starrp.models.cash import (  # noqa: F401
    CashRegister,
    CashSession,
    CashMovement,
    CashDiscrepancy,
)
from starrp.models.fiscal import (  # noqa: F401
    DocumentModel,
    Environment,
    FiscalProfile,
    FiscalConfig,
    FiscalSeries,
)
from starrp.models.invoices import (  # noqa: F401
    Invoice,
    InvoiceItem,
)
from starrp.models.inbound_nfe import (  # noqa: F401
    DFeSyncState,
    DFeDocument,
    InboundNFe,
    InboundNFeItem,
)
from starrp.models.nfe_events import (  # noqa: F401
    NFeEvent,
    NFeIssue,
)
from starrp.models.stock import (  # noqa: F401
    Warehouse,
    StockBalance,
    StockLot,
    StockMovement,
)
from starrp.models.stock_documents import (  # noqa: F401
    ConferenceMode,
    DivergenceReason,
    ReceivingDivergence,
    StockDocument,
    StockDocumentItem,
)
from starrp.models.labels import (  # noqa: F401
    LabelTemplate,
)
from starrp.models.wms import (  # noqa: F401
    BinBalance,
    StorageBin,
)
from starrp.models.assets import (  # noqa: F401
    Asset,
    AssetMovement,
    AssetDisposal,
)
from starrp.models.finance import (  # noqa: F401
    FinancialAccount,
    FinancialCategory,
    TitleStatus,
    FinancialTitle,
    Installment,
    InstallmentCharge,
    InstallmentSettlement,
    TitleAttachment,
    FinancialTransaction,
    RecurringTitle,
)
from starrp.models.devices import (  # noqa: F401
    Printer,
    Scale,
    ScaleReading,
    PrintJob,
)
from starrp.models.system import (  # noqa: F401
    AuditLog,
    IdempotencyRecord,
    NumberSequence,
    Notification,
)
from starrp.models.imports import ExportPreset, ImportJob, ImportRow  # noqa: F401
from starrp.models.reviews import Review, ReviewLink  # noqa: F401
from starrp.models.cosmos import (  # noqa: F401
    CosmosAction,
    CosmosAttachment,
    CosmosConversation,
    CosmosFinding,
    CosmosMessage,
    CosmosReport,
    CosmosTask,
    CosmosTaskEvent,
    CosmosTaskRun,
    CosmosTaskStep,
    CosmosUsage,
)
from starrp.models.market import CompetitorPrice, MarketOffer, PriceCheck, PriceSourceToken, PriceUsage  # noqa: F401
from starrp.models.seo import KeywordMetric, SeoCheck, SeoCredential, SeoUsage  # noqa: F401
from starrp.models.wms import StockAdvice  # noqa: F401
from starrp.models.background import BackgroundTask  # noqa: F401
from starrp.models.sync import (  # noqa: F401
    SyncEnvironment,
    NodeType,
    NodeStatus,
    Direction,
    Operation,
    EventStatus,
    RunType,
    RunStatus,
    ConflictResolution,
    ConflictStatus,
    SyncNode,
    SyncEvent,
)
from starrp.models.records import RecordAttachment, RecordFollower  # noqa: F401
from starrp.models.proposals import Proposal, ProposalItem, ProposalOption  # noqa: F401
from starrp.models.service_orders import ServiceOrder, ServiceOrderEntry, ServiceOrderItem  # noqa: F401
from starrp.models.hr import (  # noqa: F401
    Absence,
    ContractType,
    Department,
    Employee,
    EmployeePayItem,
    JobApplication,
    JobPosition,
    PayItemCalc,
    PayItemKind,
    PayrollCharge,
    RecruitmentForm,
    Vacation,
)
from starrp.models.boards import Board, BoardColumn, Task, TaskComment  # noqa: F401
from starrp.models.agenda import CalendarEvent  # noqa: F401
from starrp.models.messaging import IntegrationContact, OutboundMessage  # noqa: F401
from starrp.models.loyalty import CustomerPoints, LoyaltyProgram, MessageTemplate  # noqa: F401
from starrp.models.affiliates import Affiliate, AffiliateCommission  # noqa: F401
from starrp.models.sync_records import (  # noqa: F401
    SyncRun,
    SyncConflict,
    SyncDiscard,
    SyncDirty,
    SyncFileTransfer,
    SyncEnrollmentTicket,
)

# Por último, com todas as models importadas: histórico em todas (ver models/history.py).
from starrp.models.base import TimeStampedModel  # noqa: E402
from starrp.models.history import track_history  # noqa: E402

HISTORY_TRACKED = track_history(TimeStampedModel)
