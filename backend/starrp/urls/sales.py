from starrp.views import affiliates, background, commissions, loyalty, market, operations, proposals, reviews, sale_items, sales, seo, service_orders


def register(router):
    router.register("sales/items", sale_items.SaleItemViewSet, basename="sale-items")
    router.register("sales", sales.SaleViewSet, basename="sales")
    router.register("returns", operations.SaleReturnViewSet, basename="returns")
    router.register("customer-credits", operations.CustomerCreditViewSet, basename="customer-credits")
    router.register("loyalty/points", loyalty.CustomerPointsViewSet, basename="customer-points")
    router.register("outbound-messages", loyalty.OutboundMessageViewSet, basename="outbound-messages")
    router.register("commissions", commissions.CommissionViewSet, basename="commissions")
    router.register("affiliates", affiliates.AffiliateViewSet, basename="affiliates")
    router.register("affiliate-commissions", affiliates.AffiliateCommissionViewSet, basename="affiliate-commissions")
    router.register("affiliate-portal/orders", affiliates.AffiliatePortalOrderViewSet, basename="affiliate-portal-orders")
    router.register("affiliate-portal/commissions", affiliates.AffiliatePortalCommissionViewSet,
                    basename="affiliate-portal-commissions")
    router.register("reviews", reviews.ReviewViewSet, basename="reviews")
    router.register("proposals", proposals.ProposalViewSet, basename="proposals")
    router.register("service-orders", service_orders.ServiceOrderViewSet, basename="service-orders")
    router.register("price-checks", market.PriceCheckViewSet, basename="price-checks")
    router.register("seo-checks", seo.SeoCheckViewSet, basename="seo-checks")
    router.register("background-tasks", background.BackgroundTaskViewSet, basename="background-tasks")
    router.register("market-offers", market.MarketOfferViewSet, basename="market-offers")
    router.register("competitor-prices", market.CompetitorPriceViewSet, basename="competitor-prices")
