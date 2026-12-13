# AppMagic daily estimates

The adapter follows the [AppMagic API documentation](https://api.appmagic.rocks/v1/docs) and its [Swagger schema](https://api.appmagic.rocks/swagger.json). Confirm that your account permits API access to application history. A subscription to a dashboard alone may not include API access.

Provide the API login and password through the `APPMAGIC_LOGIN` and `APPMAGIC_PASSWORD` environment variables. Use a local secret manager or an interactive prompt. The adapter sends HTTP Basic authentication in a header over HTTPS. Keep credentials, authorization headers and private results out of source control.

## Scope and usage

- Each distinct native store ID triggers one `GET /v1/history/application` call for the full selected date range. ChartHarbor accepts up to 100 input IDs per operation. Check your API allowance before running a batch. If a batch fails, earlier calls may still count against your quota. There are no automatic retries.
- Choose a date range beginning on or after January 1, 2015. The adapter requests daily history and keeps each date as a separate observation. Dates without data remain absent.
- Use an Android package name for Google Play or a numeric iPhone listing ID for iOS. AppMagic reports iPad separately. This adapter excludes iPad.
- Choose a two-letter market supported by AppMagic or use `GLOBAL` for their worldwide region `WW`. Worldwide totals overlap with individual countries.

## Reading the numbers

AppMagic estimates downloads and revenue. The API describes revenue as USD excluding taxes and fees. Acquisition costs and profit are outside the scope of this metric. A missing value stays absent and an observed zero stays zero. If multiple category rows repeat a daily estimate, ChartHarbor keeps a single value and rejects conflicting values.

The contract tests use synthetic responses. Verify a single listing and date against your own account before expanding coverage.
