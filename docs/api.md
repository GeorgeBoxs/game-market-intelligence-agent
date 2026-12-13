# Metered API contracts

These adapters translate provider responses into ChartHarbor snapshots and estimates. Tests use fictional data. Verify access, fields and charges with one small request on your plan before increasing the scope.

## AppstoreSpy

A chart request targets a single date, country, store and category. The [rankings endpoints](https://api.appstorespy.com/redoc) return store IDs and positions. The adapter uses IDs as display labels when titles are absent. It does not issue extra requests for metadata. It requests the iPhone chart for iOS and the top free chart for Android.

The [estimates schema](https://api.appstorespy.com/v1/openapi.json) supports up to 100 IDs and 12 calendar months in one request. Selecting a single day still returns its calendar month. The adapter records full month boundaries, including for a month in progress. A missing measurement produces no row, while an explicit zero remains zero.

The estimates endpoint has no country parameter and its response schema does not specify a currency. ChartHarbor labels these estimates `GLOBAL` and uses `unknown` for the revenue unit. Keep such revenue separate from amounts with a known currency. See [operation prices and plan access](https://api.appstorespy.com/pricing.json) for the distinction between per-call and per-app costs.

## ASOMobile

The adapter looks up a [platform category ID](https://api.asomobile.net/categories-39491072e0) and submits one [top charts request](https://api.asomobile.net/top-charts-request-39304878e0). If the provider returns a ticket, it polls the [result endpoint](https://api.asomobile.net/top-charts-result-39307320e0) up to ten times, waiting two seconds before each poll. An unresolved ticket stops the operation. Manually restarting collection can create a second billable report.

The response contains the current chart. ChartHarbor uses the UTC observation day and absolute positions. Rank changes are computed between locally stored snapshots.

## AppBrain

The [app details endpoint](https://www.appbrain.com/docs/api/specification) takes one package name or an iOS ID prefixed with `ios-`. Each distinct ID triggers one [lookup](https://www.appbrain.com/docs/api/pricing). A failed batch may already have consumed credits for the earlier lookups.

ChartHarbor interprets `estimatedRecentDownloads` as a rolling 30-day count ending on the UTC observation day. Consecutive windows overlap. Summing them would count many of the same downloads more than once.

AppBrain requires the key in the query string. Keep full request URLs out of logs, traces and support tickets. AppstoreSpy and ASOMobile use authentication headers.

## AppTweak

[App Metrics History](https://developers.apptweak.com/reference/app-metrics-history) accepts up to five native store IDs for one device and country. ChartHarbor requests both daily first-time downloads and daily revenue in a single call, for up to 365 inclusive days. Revenue values retain the provider's currency. Null points remain missing.

Review [estimate access and pricing](https://developers.apptweak.com/reference/pricing-table) first. At 50 credits per historical metric per app, this operation consumes 100 credits per app even when the provider returns null estimates. A single day costs as much as a longer interval under this pricing model.
