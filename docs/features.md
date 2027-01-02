# Features

One row per thing a user can do or rely on. Slugs are `<area>.<feature>` in the words of `CONTEXT.md`. The tests that pin each row are listed in `docs/coverage.md`, generated from the `@feature` directives on the tests.

## query

| Slug | Feature |
|---|---|
| query.source-table | A user picks a table as a query's source and sees its rows. |
| query.source-query | A user picks another query in the workbook as a source. |
| query.references-on-save | A query's save records the tables and queries it reads before it returns, and keeps the record of what it still reads. |
| query.source-cycle-refused | Two queries cannot source each other. |
| query.interface-picker | A new query opens as a builder, a SQL editor or a script editor. |
| query.execute | A user runs the query and the result pane shows rows and columns. |
| query.execute-error | A failed run shows its message once, in the result pane. |
| query.row-count | The result pane states the total row count, and a reader's filter retires it. |
| query.result-blanks | The result grid leaves a missing number blank, as it does missing text. |
| query.select-columns | A user chooses which columns the result keeps. |
| query.select-columns-order | A user reorders the chosen columns by dragging. |
| query.remove-column | A user removes a column from the result. |
| query.rename-column | A user renames a column. |
| query.cast-column | A user changes a column's data type. |
| query.filter | A user adds a filter and the row count falls. |
| query.filter-and-or | A user joins filter rows with And or Or. |
| query.filter-operators-by-type | The operators listed depend on the column's type: text, number or date. |
| query.filter-number-range | A number filter lists presets cut from the column's own smallest and largest values, and a between range. |
| query.filter-values | A text filter lists the column's distinct values to pick from. |
| query.filter-relative-date | A user filters on a date with the relative date picker: last, current or next N days, weeks, months, quarters, years, fiscal years or fiscal quarters. |
| query.fiscal-quarter | A fiscal quarter counts three months at a time from the fiscal year start, as a span unit and as a date grain. |
| query.filter-relative-date-include-current | A relative date span can take in the current period. |
| query.filter-relative-date-shift | A relative span can be measured from a shifted anchor rather than today. |
| query.filter-date-on-datetime | A date picked for a Datetime column names that whole day, whichever operator compares it. |
| query.filter-is-set | A user filters rows to those with or without a value. |
| query.filter-expression | A user converts a filter row into a free-form expression. |
| query.filter-row-duplicate | A user duplicates or removes one filter row. |
| query.filter-from-column-header | A user builds a quick filter from a result column's header menu. |
| query.join | A user joins a second table and sees its columns. |
| query.join-type | A user picks an inner, left, right or full join. |
| query.join-columns-to-add | A user picks which columns of the joined table the result takes. |
| query.join-expression | A user writes a free-form join condition instead of matching two columns. |
| query.union | A user appends the rows of another table or query. |
| query.union-distinct | A user drops duplicate rows after appending. |
| query.mutate | A user adds a calculated column from an expression and sees it in the result. |
| query.mutate-inline | A user adds a calculated column from the empty column at the end of the grid. |
| query.expression-validation | An expression with a syntax error or an unknown column is refused with a message that names the problem. |
| query.expression-cannot-run-code | An expression is checked without being executed and cannot escape into arbitrary code. |
| query.expression-cannot-reach-files | An expression cannot read or write files or open connections. |
| query.expression-sandbox | An expression reads Frappe data only with the permissions of the user it runs as. It cannot write, make outbound requests, run SQL, enqueue a job, call a method, send mail or register a commit hook. |
| query.expression-json | An expression reads a key out of a JSON column, typed, and blanks a placeholder value. |
| query.expression-help | The expression editor autocompletes and lists the available functions. |
| query.expression-error-names-operation | An expression that fails in a run is refused with a message that names the operation, the expression and the cause. |
| query.error-names-operation | A query that fails in a run is refused with a message that names the operation it failed in, and for a query it reads, that query's title. The failure keeps its class. |
| query.error-detail | A failed run tells everyone which operation failed and its class, and only whoever may edit the query the cause and the expression. |
| query.expression-column-named-like-function | A column named like a function, such as `day`, reads as the column where an expression uses it as a value, and as the function where it calls it. |
| query.expression-date-diff | `date_diff` counts whole hours, minutes or seconds between two datetimes, and days between their dates. Weeks, months, quarters and years follow each database's own rule. |
| query.expression-first-last-row | `is_first_row`, `is_last_row` and `filter_first_row` pick the end of each group in the order of their keys, and refuse a call with no key. A key wrapped in `asc()` or `desc()` keeps its own direction. |
| query.expression-window-min-max | `min` and `max` with `group_by` give each row the smallest or largest value of its group, skipping nulls; a group of only nulls reads null. A filter or `order_by` keeps that meaning. |
| query.expression-period-value | `previous_period_value`, `next_period_value` and `percentage_change` read the period a given number of grains away from the row's own, at the grain its date was summarized by or the one passed, and refuse a date with neither. A period with no row, a row with no date, and a change from zero read as null. |
| query.expression-column-named-like-io | A column whose name starts like an I/O method, such as `from_plan`, reads as a column in an expression. |
| query.summarize | A user groups rows by a dimension and aggregates measures. |
| query.summarize-grain | A date dimension in a summarize groups at a grain, and a time column only at a clock grain. |
| query.summarize-aggregations | A measure aggregates as sum, count, average, min, max or distinct count. |
| query.summarize-row-count | Count of rows, `count()` and `count_if(condition)` count every row, also one whose first column is empty. With a column, they count its non-null values. |
| query.summarize-currency-carried | A money measure carries its currency code beside it, hidden from column lists and exports. |
| query.order-by | A user sorts the result by a column, ascending or descending. |
| query.limit | A user caps the number of rows the query returns. |
| query.pivot-wider | A user pivots a dimension's values into columns, with the smaller values folded into Others. |
| query.custom-operation | A user adds a Python expression as a pipeline step. |
| query.sql-column | A user adds a column from a raw SQL expression written in the source's dialect. |
| query.unknown-operation-refused | A pipeline holding an operation this version does not know is refused, not silently skipped. |
| query.native-sql | A user writes native SQL against a data source and runs it. |
| query.native-sql-error-text | SQL that does not parse is refused with the parser's message as plain text. |
| query.native-sql-one-statement | Native SQL is one statement; more than one statement, a table in a schema the data source does not read, a table function or a function that runs a query is refused. |
| query.native-sql-schema-qualified | Native SQL on a PostgreSQL data source names a table as `schema.table` for any schema the data source reads. |
| query.native-sql-read-only-source | Native SQL runs on a read-only PostgreSQL server, such as a hot-standby replica, and writes nothing to it. |
| query.native-sql-format | A user reformats the SQL text. |
| query.native-sql-schema-explorer | A user browses the source's tables and columns and inserts a name into the SQL. |
| query.native-sql-autocomplete | The SQL editor autocompletes table and column names. |
| query.script | A user writes a Python script that assigns `results` and runs it as a query. |
| query.script-variables | A user passes variables into a script, and changing one re-runs it. |
| query.script-force-run | A user re-runs a script ignoring the cached result. |
| query.script-logs | A script's prints and errors, with the failing line number, show in a log panel. |
| query.script-sandbox | A script reads Frappe data and may make outbound HTTP requests; it cannot enqueue a job, call a method, send mail, write to the database or register a commit hook. |
| query.script-author | Only an Insights Admin adds or changes a script, an expression that runs SQL, or a SQL query that calls a stored procedure. One that another user wrote keeps running. An import or copy that brings one in is refused, and the error names the queries and charts. |
| query.step-back | A user steps back to an earlier operation and the result rewinds to that point. |
| query.remove-operation | A user removes an operation mid-pipeline. |
| query.reopen-operation | A user reopens an operation's editor to change it. |
| query.undo-redo | A user undoes and redoes pipeline edits. |
| query.view-sql | A user opens View SQL and sees the SQL the last run executed. |
| query.rename | A user renames a query. |
| query.duplicate | A user duplicates a query in the workbook. |
| query.copy-paste | A user copies a query as JSON and pastes it into a workbook, references pointing at the new copy. |
| query.data-store-toggle | A user switches a query between the live connection and the data store. |
| query.refresh-stored-tables | An admin re-imports the data store tables a query reads. |
| query.download-results | A user downloads the result as CSV or Excel. |
| query.download-cell-is-data | A downloaded cell that looks like a spreadsheet formula opens as text, while handles, emails, phone numbers and headers are untouched. |
| query.result-find | A user searches within the result rows and columns. |
| query.result-pagination | A user pages through the result rows. |
| query.result-timing | The result pane states how long the run took, or that it came from cache. |
| query.result-cache | A re-run reads the result from the cache, with infinity and NaN read back as blanks. |
| query.result-values | A run returns dates, times with their time zone, decimals, booleans, blanks and an empty result as the source holds them, from the data store and a live connection. |
| query.result-raw-row | The raw row behind a formatted result row is the one at the same position, across re-runs. |
| query.result-drill | A user clicks a cell of a summarized result and drills into it as a chart would. |
| query.conditional-formatting | A user highlights result cells by a rule or colors them on a scale. |
| query.alerts-open | A user opens the list of alerts on a query and searches it. |

## charts

| Slug | Feature |
|---|---|
| charts.type-number | A user shows a query as a Number chart, one card per reading. |
| charts.type-bar | A user shows a query as a Bar chart. |
| charts.type-line | A user shows a query as a Line chart. |
| charts.type-row | A user shows a query as a Row chart. |
| charts.type-donut | A user shows a query as a Donut chart. |
| charts.type-funnel | A user shows a query as a Funnel chart. |
| charts.type-table | A user shows a query as a Table chart. |
| charts.type-map | A user shows a query as a Map, one value per region. |
| charts.type-bubble | A user shows a query as a Bubble chart, one measure against another. |
| charts.type-sankey | A user shows a query as a Sankey diagram. |
| charts.type-heatmap | A user shows a query as a Heatmap. |
| charts.every-type-covered | Every chart type derives its query, and a type added without a derivation is caught. |
| charts.every-type-draws-what-the-result-holds | Every chart type hands its renderer only what the result holds: no null turned into 0 or "null", and a type that passes rows on passes every one. A type added later is checked too. |
| charts.switch-type-keeps-config | A user changes chart type and the config survives where the new type has the same slot. |
| charts.query-picker | A user picks which workbook query the chart reads. |
| charts.title | A user titles a chart. |
| charts.description-and-info | An author gives a chart a description under its title and info behind a mark beside it, and every reader of the chart sees both. On a Number chart, info belongs to each reading and sits beside its name. |
| charts.missing-slot-message | A half-configured chart says which slot is missing, in the words the form uses. |
| charts.preview | The builder previews an unsaved config and shows the rows and SQL that fed it. |
| charts.preview-table-sort | A user sorts the preview rows by a column. |
| charts.preview-table-grain | A user picks a date column's grain from the preview table header. |
| charts.x-axis | A user picks the dimension plotted on the x-axis; text reads as categories, a date as a timeline, a number as a quantity. |
| charts.y-axis-series | A user adds one or more measures as series. |
| charts.measure-aggregation | A user picks a measure's aggregation, then its column. |
| charts.measure-expression | A user writes a measure as a custom expression and names it. |
| charts.measure-unit | A measure prints as a plain number, a percent, or a currency read from the site or from a column. |
| charts.dimension-label | A user relabels a dimension. |
| charts.dimension-grain | A user sets a date dimension's grain and the chart groups by it. |
| charts.auto-grain | A date x-axis at the Auto grain groups by the finest grain that fits the stretch the reader asked for: the one its date filters bound, or its rows' span when they leave an end open. Every reader of the chart reads that grain. |
| charts.split-by | A user splits the series by a dimension and sees one series per value. |
| charts.split-by-max-values | A user caps how many split values are plotted; the rest fold into Others. |
| charts.tooltip-measures | A user adds measures that print in the tooltip only. |
| charts.series-type | A user plots one series as a line over bars, or as bars. |
| charts.series-align | A user measures a series against a second value axis on the right. |
| charts.series-color | A user colors a series, and a color change does not re-run the query. |
| charts.series-data-labels | A user shows value labels on one series or on the whole axis. |
| charts.axis-label | A user shows and names the y-axis label. |
| charts.axis-min-max | A user pins the y-axis scale bounds. |
| charts.axis-short-numbers | A value axis prints its ticks shortened, such as `4Cr` or `1.2M`; a tooltip prints the value in full. |
| charts.bar-stack | A user stacks the bars; a chart with bars on both axes cannot stack. |
| charts.bar-normalize | A user normalizes stacked bars to shares of the whole. |
| charts.bar-overlap | A user overlaps bars instead of grouping them. |
| charts.line-smooth | A user plots a line series curved. |
| charts.line-area | A user fills the area under a line. |
| charts.line-stack | A user stacks or unstacks a line chart's areas and bars; a flag the bar options left cannot keep them stacked. |
| charts.line-data-points | A user shows a marker on each point of a line. |
| charts.reference-lines | A user plots a reference line at a constant or at the average, median, min, max or sum of a measure, with a label, color and dash. |
| charts.trend-line | A user turns on a series' trend line on a date or number x axis, unless the series is stacked with another: the straight fit through its points where the axis plots them, drawn dashed in the series' color. |
| charts.sort | A user sorts a chart by a column and flips the direction; a date axis runs forwards unless the author turns it. |
| charts.filter | A user filters a chart independently of its query. |
| charts.limit | A user caps the rows the chart's query returns. |
| charts.config-typed-values | A number a user types into a chart's settings is stored as a number, and a column they pick is stored as that column alone. |
| charts.style-change-no-rerun | A change to labels, colors or number format re-renders the chart without re-running its query; a measure or comparison change re-runs it. |
| charts.number-format | A user sets a prefix, suffix and decimals for the chart, and one measure overrides it key by key. |
| charts.number-format-shorten | A user abbreviates large numbers. |
| charts.number-format-older-spellings | A chart saved with an older format spelling prints the same as before. |
| charts.currency-number-format | An amount groups its digits by its currency's number format, and a plain number by the site's, as in Desk. |
| charts.currency-decimals | An amount prints the places of its currency's number format, or the site's currency precision, unless the chart states its own, as in Desk. |
| charts.number-readings | A user adds several readings to a Number chart, each with its own settings that follow it when reordered or removed. |
| charts.number-reading-color | A user colors one reading's value. |
| charts.number-negative-is-better | A user marks a reading so that a decrease reads as an improvement. |
| charts.number-period | A user picks the period a card reads: a span the engine resolves against the clock, or a grain the card groups by. |
| charts.number-period-last-n | A user sets how many units a Last N period spans. |
| charts.number-period-include-current | A user includes the in-progress period in a card's window. |
| charts.number-period-from-dashboard | A card that states no Period reads a dashboard's `within` date filter as its Period, so its comparison steps back from the dashboard's span. Any other date filter only narrows its rows. |
| charts.number-date-column | A user picks the date column a card's period and sparkline read. |
| charts.number-target | A user aims a reading at a constant or a measure, and the card prints the target beside the reading. |
| charts.number-target-gap | A user prints a reading's gap to its target in the delta row, as a percent change or a difference, under a caption of their own. |
| charts.number-comparison | A user compares a reading with the previous period or the same period last year, and the card states the change. |
| charts.number-comparison-show | A user prints a comparison as a percent change or as a difference in the value's own units. |
| charts.number-comparison-caption | A user writes a caption for the comparison row. |
| charts.number-progress | A user draws a bar under a card for how far its reading has come: towards its target, or out of 100% for a percent. |
| charts.number-sparkline | A user plots a trend under a card, split one grain finer than its period and filtered the same way. |
| charts.donut-max-slices | A user caps the slices plotted; the rest collapse into a tail. |
| charts.donut-inline-labels | A user prints the shares on the slices instead of a legend. |
| charts.funnel-stages | A user builds a funnel from several measures, one stage each, or from a label and value column. |
| charts.table-rows-columns-values | A user lays out a Table chart as row dimensions, pivot columns and measures. |
| charts.table-max-column-values | A user caps how many pivoted columns are shown. |
| charts.table-column-width | A user fixes a column's width. |
| charts.table-wrap-text | A user wraps long text in a column. |
| charts.table-pin-column | A user pins a column so it stays visible while scrolling. |
| charts.table-totals | A user adds a totals row or a totals column. The total of a measure that does not add up, such as an average or a rate, is that measure over every row, or blank when there is none to show. |
| charts.table-color-scale | A user colors cells by magnitude. |
| charts.table-deviation-formatting | A user tints the cells of a Table column that sit clearly above or below the column's median or average, leaves the rest plain, and a reader sees why on hover. |
| charts.table-data-bars | A user draws a bar beside each number of a Table column, scaled to the column's largest value. |
| charts.table-change-from | A user prints a Table column's number with its change from another column the query returns, and that column leaves the grid. |
| charts.table-blank-empty-cells | A user leaves a Table chart's missing numbers blank instead of printing them as 0. |
| charts.table-conditional-formatting | A user adds a formatting rule to a Table chart and it reaches the column, or every pivoted column, it names. |
| charts.table-header-sort | A user sorts a Table chart by clicking a column header, and the sort is saved to the chart. A reader who may read its rows sorts their own view without changing the chart. |
| charts.table-record-link | A Table cell that names a desk document opens its form; every other cell stays a value. |
| charts.table-pager | A reader who may read a Table chart's rows pages past its first page and sees the row count. A reader who may see only the chart itself gets only its first page. |
| charts.table-loading | A Table chart's card, not its grid, veils a run in flight. |
| charts.table-renders-outside-dashboard | A Table chart renders its rows outside a dashboard. |
| charts.map-type | A user picks the world or India map. |
| charts.map-region-mapping | A user maps a region name the data uses to the name the map knows, and clicks resolve back to the rows. |
| charts.map-color-scale | A map colors regions in classes cut where the data parts. |
| charts.bubble-size-name-color | A user sizes bubbles by a measure, names them by a column and colors them by a dimension. |
| charts.bubble-data-labels | A user prints each bubble's name beside it. |
| charts.bubble-quadrants | A user cuts the bubble plot into quadrants at a value on each scale. |
| charts.sankey-source-target-value | A user picks the source, target and value columns of a Sankey; a counting value column is summed so ribbons keep their width. |
| charts.sankey-orientation-align | A user sets a Sankey's orientation and node alignment. |
| charts.heatmap-two-cuts | A user cuts a heatmap by two dimensions and colors cells by a measure; both cuts are sorted and one column cannot cut twice. |
| charts.heatmap-palette-range | A user picks a sequential or diverging palette and pins the ends of the color scale. |
| charts.heatmap-show-values | A user prints the number inside each heatmap cell. |
| charts.refresh | A user re-runs a chart's query. |
| charts.one-snapshot | A card gets a chart's definition and its rows in one response. Only Refresh, a page reload or the author's own save in that tab replaces them. |
| charts.export-rows | A reader who may read a chart's rows downloads them as CSV or Excel, up to the site's export limit. |
| charts.export-png | A user downloads a chart as a PNG. |
| charts.duplicate | A user duplicates a chart in the workbook. |
| charts.reset-options | A user resets a chart's config to defaults. |
| charts.view-sql | A user sees the SQL a chart's last run executed. |
| charts.copy-paste | A user copies a chart as JSON and pastes it into a workbook with its query. |
| charts.expand | A user opens a chart full-size. |
| charts.retry | A user retries a chart or a reading after a failed run. |
| charts.reset-filters | A user clears a card's own filters and takes the grid filters reaching it back to their defaults in one step. |
| charts.rename-while-saving | A user renames a chart while it saves and the newer name wins. |
| charts.drill-rows | A user clicks a segment and views the rows behind it, ranked by the clicked measure. |
| charts.drill-changed-chart | A drill from a card whose chart changed after the card loaded says so, instead of drilling into the chart as it is now. |
| charts.drill-segment | A click on a bar, wedge, cell, flow or reading pins the segment's dimension values, and a split or pivot segment pins both its axis and its series. |
| charts.drill-date-segment | A click on a date segment covers the whole bucket the chart grouped by, and a time bucket filters by the clock. |
| charts.drill-number-card | A card's drill reads the period it states, not the comparison periods it also fetched. |
| charts.drill-breakdown | A user breaks a segment down by another column and sees a ranking, cut to the top rows with the full count stated. |
| charts.drill-breakdown-options | The break-down menu lists the chart's other dimensions first and drops what the path already pins. |
| charts.drill-breakdown-shape | A breakdown renders itself as a row chart, a line, bars, a donut or a grid from the answer's shape, not the column type. |
| charts.drill-additive | A breakdown renders as parts of one whole only when its groups add up to the segment above. |
| charts.drill-grain | A user re-asks a breakdown level at another date grain, and a date breakdown buckets at a grain derived from the segment's span. |
| charts.drill-breadcrumbs | A user steps back to an earlier drill level through the breadcrumb trail, and a level already asked for is not fetched again. |
| charts.drill-conditional-measure | Drilling a conditional measure filters the rows by the condition the measure counted. |
| charts.drill-record-link | A drilled row names the desk document it opens. |
| charts.drill-surface-bound | A drill reaches only the columns the chart already published and never leaks the query behind it. |
| charts.drill-open-as-query | A user opens a drill level as a new query in the workbook and edits its pipeline. |
| charts.drill-rows-filter | A user adds ad-hoc filters over the drilled rows. |
| charts.drill-rows-state | A reader sorts, finds and pages the rows behind a segment, and the server applies each within the same segment. |
| charts.drill-rows-export | A reader exports the rows behind a segment, with the sort and find they applied. |

## dashboard

| Slug | Feature |
|---|---|
| dashboard.loads | A dashboard loads with every chart rendered. |
| dashboard.create-add-chart | A user creates a dashboard and adds a chart to it. |
| dashboard.chart-placement | An added chart takes half the grid's width, beside the last card of the bottom row while the row has room. |
| dashboard.chart-selector | A user searches the chart list and selects all or none. |
| dashboard.drag-chart-from-sidebar | A user drags a chart from the sidebar onto the grid. |
| dashboard.move-resize | A user moves and resizes an item; the item it lands on is pushed out from under it. |
| dashboard.compact-layout | A user turns gap-closing on or off; a new dashboard closes its gaps. |
| dashboard.breakpoints | A user arranges the grid per width; a narrow grid stacks cells the author never arranged and keeps the ones they did. |
| dashboard.cell-height-rule | A Number cell takes the height its reading needs: a delta row when compared, a bar when it shows progress, a sparkline band when trended. Number cells in one row take the tallest one's height. |
| dashboard.number-cell-per-reading | A Number chart on a dashboard is one cell per reading, each showing only the reading it names. A reading added to the chart later gets a cell beside its others on every dashboard that shows it, and a reading removed takes its cell; a cell the author removed stays removed. |
| dashboard.number-card-fits | A Number card prints its whole reading: a long number is set smaller in a narrow card, and a preview's cards wrap rather than shrink past the width a reading needs. |
| dashboard.filter-add | A user adds a dashboard filter with a label and a type. |
| dashboard.filter-links | A user links a dashboard filter to a chart's column and the chart refilters; an unlinked chart is left alone. |
| dashboard.filter-values | A dashboard filter lists the distinct values, or the number range, of the column it links. |
| dashboard.filter-excluded-values | A dashboard filter lists the values the other filters leave no rows for after the ones they leave, dimmed, and a reader can still pick one. |
| dashboard.filter-date-periods | A date filter lists the years, fiscal years and months its column has rows in under the other filters, a year opens onto its quarters, and a pick keeps that whole period. |
| dashboard.filter-datetime | A Datetime dashboard filter keeps a from–to range to the minute, or a span of the last minutes or hours that ends when the chart is read, so a refresh moves it. An Auto axis under such a window reads by the minute up to three hours, then by the hour. |
| dashboard.filter-default | A user sets a filter's default operator and value. |
| dashboard.filter-user-default | A filter's default is the reader's own user default, such as their company. |
| dashboard.filter-icon | A user picks an icon for a filter's trigger. |
| dashboard.filter-clear | A reader clears a dashboard filter's value. |
| dashboard.filter-row | No card shares a row with a dashboard filter; of the two, the one placed lower moves below the other. |
| dashboard.text-block | A user adds a text block and its rich text is saved safe to render. |
| dashboard.remove-item | A user removes an item from the dashboard. |
| dashboard.item-layout-ids | Save gives an item with no grid cell, part of one or one the grid cannot read its type's size at the left, below the others; a Number chart gets one card's width. An item whose cell id an earlier item holds gets a new id. |
| dashboard.reset-layout | A user discards unsaved layout changes. |
| dashboard.rename | A user renames a dashboard. |
| dashboard.duplicate | A user who may edit the workbook duplicates a dashboard in it; the copy shows the same charts, filters and layout. |
| dashboard.refresh | A reader reloads a dashboard's chart data, with or without the cache. |
| dashboard.card-follows-edits | A card re-renders after its chart's config or its query was edited while the dashboard was closed. |
| dashboard.export-png | A user downloads a dashboard as a PNG. |
| dashboard.card-filter | A reader narrows one card with its own filter, and the filter lists only what the card shows. |
| dashboard.card-find | A reader searches the rows a table card shows. |
| dashboard.drill | A reader drills from a dashboard card under the dashboard's filters. |
| dashboard.edit-chart | A reader with access jumps from a card to the chart in its workbook. |
| dashboard.list | A user browses dashboards, last opened first, and filters them by title, workbook, chart, data source or access. An admin also lists the dashboards nobody gave them. |
| dashboard.list-view | A user switches the Dashboards page between cards and a list with the workbook list's columns; the page opens in the view that user picked last. |
| dashboard.favorite | A user marks a dashboard as a favorite. |
| dashboard.preview-image | A dashboard card shows a preview image, generated by a browser that opens only that dashboard with a one-time key. The image stays after a chart or query on the dashboard changes, until an editor refreshes it or the dashboard's items change. |
| dashboard.image | A user, or an agent on their behalf, gets an image of a whole dashboard as they see it: their own rows, under the filter values they send. Frappe without a whole-page capture refuses. |
| dashboard.save-without-preview | A dashboard saves while the job queue is too full to take its preview job. |
| dashboard.preview-same-rows | A dashboard shows its preview only while every reader sees the same rows: nobody but its owner may open it, or each chart on it runs as its owner or reads no site table, no table with a Table Restriction and no script. Such a chart's preview shows only to a reader who may read its tables. Elsewhere it shows a placeholder. |
| dashboard.actions-menu | The menu of a dashboard's other actions shows only an icon and has a name for screen readers. |
| dashboard.open-workbook | A reader with access opens the dashboard's workbook. |
| dashboard.route | A dashboard gets a unique route from its title. A route a user sets stays after a rename, and a cleared route is made again. |
| dashboard.shipped-read-only | A dashboard an app ships is read-only outside developer mode, even to its owner. |

## workbook

| Slug | Feature |
|---|---|
| workbook.create | A user creates a workbook from the list or the home page. |
| workbook.open-tabs | A user opens a workbook and switches between its query, chart and dashboard tabs. |
| workbook.not-found | A workbook that does not exist, that the reader may not open, or that fails to load says so in place of the workbook. |
| workbook.rename | A user renames a workbook. |
| workbook.save | A workbook saves and survives a reload. |
| workbook.edit-together | Two people edit the same query, chart or dashboard. Edits to different fields are both kept, and when both changed one field the author picks which to keep. |
| workbook.live-updates | An open query, chart, dashboard or workbook with no unsaved edits shows what someone else saved. |
| workbook.delete | A user deletes a workbook and its queries, charts and dashboards go with it. |
| workbook.add-items | A user adds a query, a chart on the active query, or a dashboard from the sidebar. |
| workbook.remove-item | A user removes a query, chart or dashboard from the sidebar. |
| workbook.folders | A user creates, renames and removes folders and moves items into them. Opening an item opens its folder. |
| workbook.reorder | A user reorders items and folders by dragging, and a stale item in the order is skipped. |
| workbook.duplicate | A user duplicates a workbook into an independent copy with the same folders. |
| workbook.copy-paste | A user copies a workbook as JSON and pastes it as a new workbook, every reference pointing at the new copies. |
| workbook.lineage | A user views the table-to-query lineage graph and jumps to a query from it. |
| workbook.list | A user lists the workbooks they created, were shared, or both, and loads more. The default holds what the user owns or was given, admins included. |
| workbook.list-everyone | An admin also lists the workbooks nobody gave them. |
| workbook.list-filter | A user filters workbooks by title, or by a query, chart, dashboard, data source or table they contain. |
| workbook.home-recent | The workbook list puts the workbook modified last first. |
| workbook.open-in-desk | An admin opens a workbook in Desk. A chart goes to desk through Show in Desk. |
| workbook.read-only-shield | A viewer sees the workbook marked read-only. |
| workbook.refused-action | An action on a query, chart or dashboard that the server refuses shows the reason as one toast, and the console reports no uncaught error. |

## standard

| Slug | Feature |
|---|---|
| standard.file-format | A workbook file holds the workbook and its queries, charts, dashboards and folders, each under its own key. A file in the older wrapped format still imports. |
| standard.ship | An app ships a workbook as one file, and importing it gives the site the workbook and its members under the names in the file. |
| standard.resync | Importing a changed file updates the members the site has and deletes the members the file dropped. A dropped member that a desk document still renders is kept and logged. A kept member is not written to the file, and a migrate deletes it once no desk document renders it. |
| standard.read-only | Outside developer mode, a standard workbook and its members refuse an edit, a delete, a rename and a new member added by the site. |
| standard.duplicate | A user with an Insights role duplicates a standard workbook from its menu or from one of its dashboards, and the copy is the site's own to edit. |
| standard.export-on-save | In developer mode, saving a standard workbook or any of its members writes its file, and deleting, renaming or unmarking it moves or removes the file once the change commits. A change that rolls back leaves the file. |
| standard.mark | In developer mode, an author marks a workbook standard. The workbook takes the name the author gives, its members get readable names, and every reference is updated. |
| standard.export-to-app | On a developer-mode bench, the workbook menu shows "Export to app…" for a workbook that no app ships yet. The dialog picks a module of an installed app, names the workbook and shows which file the export writes. |
| standard.runs-as-the-reader | A standard chart cannot be saved to run as its owner, so it always runs as whoever reads it. |
| standard.read-rules | A standard chart reads its tables under the same rule as every chart: on site data, desk permissions alone. |

## shared

| Slug | Feature |
|---|---|
| shared.dashboard-link | A user makes a dashboard Public and a logged-out visitor opens its link and sees its charts. |
| shared.chart-link | A user makes a chart Public and a logged-out visitor opens its link. |
| shared.revoke | A dashboard or chart narrowed from Public stops opening for a visitor. |
| shared.copy-link-embed | A user copies the public link or an iframe embed snippet. |
| shared.rows-are-the-owners | A visitor on a public chart sees the rows its owner can see, because a Public chart cannot run as its reader. |
| shared.publish-needs-share | Only a user who can edit its workbook can widen who may read a chart or dashboard, Public included, and the Builder shows Share only to them. Narrowing needs only write. |
| shared.chart-on-public-dashboard | A chart on a Public dashboard opens for a visitor through that dashboard and shows its owner's rows. A dashboard cannot be made Public while a chart on it runs as its reader. |
| shared.public-methods-bounded | A visitor reads only through the View endpoints and cannot run any document method. |
| shared.no-drill | A visitor sees a public chart and nothing behind it: no drill, later page, row count, card filter or file. |
| shared.filters-on-public-dashboard | A visitor uses a public dashboard's filters and card filters, routed by that dashboard's own links. |
| shared.reference | A dashboard opens by its docname or its route, a chart by its docname. |
| shared.old-name-resolves | A link that names a dashboard or chart by its v2 name still opens it. |
| shared.missing-link | A link to a chart that cannot be read says so instead of loading forever. |
| shared.currency-for-guest | A visitor sees amounts in the site's currency symbol. |
| shared.read-once | Several cards showing one chart under the same filters ask the server once. |
| shared.guest-rate-limit | A visitor's reads are rate limited by IP. A signed-in reader gets ten times the limit, counted per user where Frappe can. The server's image browser is not counted. |

## desk

| Slug | Feature |
|---|---|
| desk.dashboard-island | A desk Dashboard linked to an Insights dashboard shows the Insights dashboard instead of its own. Desk renders an unlinked one itself. |
| desk.chart-island | A desk Dashboard Chart linked to an Insights chart shows the Insights chart instead of its own. Desk renders an unlinked one itself. |
| desk.number-card-island | A desk Number Card linked to an Insights chart shows the Insights chart instead of its own number. A Number chart shows its first reading in the card's own number style, with no second title or border. Desk renders an unlinked one itself. |
| desk.show-in-desk | "Show in Desk" on a saved chart opens a desk Number Card for a Number chart, or a Dashboard Chart for any other, that shows the chart. It opens the one already made if there is one. Only the chart's readers see it. A card of a chart with several readings is labelled with the reading it shows. |
| desk.pick-chart | A System Manager picks an Insights chart on a new Dashboard Chart or Number Card and saves it, named as Show in Desk names it. The form hides desk's own definition, previews the chart, opens saved, and offers Number charts for a Number Card and every other chart for a Dashboard Chart. |
| desk.chart-form | The form of a Dashboard Chart or Number Card that shows an Insights chart says that users with an Insights role see it when the chart's sharing in Insights allows them, links a sharer to the chart's Share dialog, and titles its preview with a link to the chart. Is Public reads as what it does: others can add it to their dashboards. |
| desk.dangling-claim | A migrate lists each desk Dashboard, Dashboard Chart and Number Card that links to an Insights dashboard or chart that no longer exists, and never fails because of one. |
| desk.shipped-claim | A desk Dashboard, Dashboard Chart or Number Card an app ships links the Insights content its file names, even when the app was installed before Insights. |
| desk.without-islands | On a Frappe without desk islands, Insights installs and migrates, offers no Show in Desk, and adds nothing to desk's Dashboard, Dashboard Chart and Number Card. |
| desk.uninstall | Removing Insights removes the fields that link desk documents to Insights content, so every desk Dashboard, Dashboard Chart and Number Card still opens. |
| desk.dashboard-page | On a frappe with page islands (not v16), `/app/insights-dashboard/<dashboard>` shows that dashboard to a desk user. The route, or a sidebar item's route options, names the dashboard. |

## data-source

| Slug | Feature |
|---|---|
| data-source.connect-admin-only | Only an admin is offered New Data Source, since only an admin may connect one. |
| data-source.connect-mariadb | A user connects a MariaDB database with host, port, database, username and password. |
| data-source.site-db-socket | The site's own database connects over the socket the site config names, as Frappe does. |
| data-source.connect-postgres | A user connects a PostgreSQL database, naming a schema. |
| data-source.connect-clickhouse | A user connects a ClickHouse database. |
| data-source.connect-duckdb | A user connects a DuckDB file by URL. |
| data-source.local-file-in-private-files | A local DuckDB or SQLite source opens only a file inside the site's private files; a name that leads out is refused before anything is opened. |
| data-source.test-connection | A user tests a new connection before adding it and the result reports. |
| data-source.ssl | A user encrypts a connection, and a CA certificate turns encryption into verification. |
| data-source.connection-error-detail | A failed connection tells everyone it failed and only whoever may edit the source why. |
| data-source.credentials-stay-with-admins | A data source's credentials never reach a non-admin, while its title stays readable. |
| data-source.upload-file | A user uploads a CSV, Excel or JSON file and it becomes a queryable table. |
| data-source.upload-table-name | A user names the table an upload becomes and can reset the file. |
| data-source.list | A user browses data sources and searches them by title. |
| data-source.table-list | A user browses a data source's tables and searches them by name. |
| data-source.table-preview | A user previews a table's first rows, columns and row count, seeing only rows they may read. |
| data-source.update-tables | A user re-syncs the table list; a re-spelled table is renamed, not duplicated, and every referrer follows. |
| data-source.table-links | A Frappe site source infers table links between its tables to suggest joins. |
| data-source.postgres-schema | A Postgres table name includes its schema only while the source reads several schemas. |
| data-source.division-by-zero | A division by zero returns null on PostgreSQL, as it does on MariaDB. |
| data-source.table-label-is-text | A table label renders as text in Desk, never as markup. |
| data-source.table-stats | A table's stats name only the queries the caller may read and the newest completed import. |

## permissions

| Slug | Feature |
|---|---|
| permissions.viewer-sees-granted | A viewer sees only the workbooks granted to them, and loses one when its share is removed. |
| permissions.viewer-cannot-edit | A viewer cannot edit a workbook they can read, nor add folders or reorder its items. |
| permissions.share-workbook-user | A user shares a workbook with another user as viewer or editor, or removes them. |
| permissions.share-workbook-org | A user opens a workbook to the whole organization as view or edit. |
| permissions.share-user-lookup | The share dialog finds users by name or email and shows nothing but directory fields; an admin can turn lookup off. |
| permissions.member-stays-in-its-workbook | A dashboard, chart, query, folder or alert stays in the workbook it was made in; no save moves it to another. |
| permissions.member-write-follows-workbook | Write and share on a dashboard, chart, query, folder or alert come only from write on its workbook; owning it grants nothing, and a share or a team grant on a dashboard or chart gives read and no more. |
| permissions.member-row-saved-with-member | A child table row of a dashboard, chart or query is saved or deleted only with its parent document. |
| permissions.member-share-names-a-reader | A share on a dashboard or chart names one person and gives read. Any other share on a workbook member is refused; share its workbook instead. |
| permissions.share-dashboard | A user shares a dashboard with specific people, and a share grants read but not write. |
| permissions.visibility | A user sets who may read a chart or dashboard: Private, Roles, Everyone or Public; no level grants more than read. |
| permissions.chart-run-as-owner | A chart filters its rows by each reader's permissions by default, and by its owner's while Run as owner is checked. |
| permissions.run-as-owner-lapses | A chart set to run as its owner runs as each reader once its owner is disabled or may no longer edit its workbook, and any editor of the chart may turn the setting off. |
| permissions.chart-access-follows | A chart is readable through its own share, its workbook, or a dashboard it sits on, which grants read and nothing more; its query is readable through the chart, never through the dashboard. |
| permissions.team-grant | An admin creates a team, adds members and grants it data sources and tables; the grant reaches that team only. On the site database a grant gives nothing: desk permissions alone decide. |
| permissions.team-off-open | With team permissions off, every Insights user sees every data source and table, and grants are inert. |
| permissions.no-source-access-no-query | A user without access to a data source cannot query it. |
| permissions.table-row-restriction | An admin uses an expression to restrict which rows of a table a team's grant gives. It never removes rows that another team grants, and it does not apply on the site database. |
| permissions.admin-bypass | An admin sees every data source and table whatever the grants say. |
| permissions.non-insights-user | A user without an Insights role reads only the charts and dashboards whose visibility allows them, and calls no other endpoint. |
| permissions.reader-app | A user without an Insights role who opens the app gets only the dashboards they may open, with no workbooks, data sources or settings, or one line saying they may open none. |
| permissions.download-gated | A download needs the role's export permission, access to the query, and the site-wide download toggle. |
| permissions.chart-cannot-link-unreadable-query | A chart cannot name, or be repointed to, a query its author cannot read. |
| permissions.dashboard-cannot-hold-unreadable-chart | A dashboard cannot hold a chart of another workbook, or one its author cannot read. |
| permissions.query-reference-checked | A query cannot source a query its author cannot read, saved or sent inline. |
| permissions.request-body-not-trusted | Access is decided against the stored document, never against claims in the request. |
| permissions.authoring-needs-role | Only a user with an Insights role previews or drills an unsaved config, and only over queries they can read. |
| permissions.denied-says-no-access | Content a reader may not read answers No Access, and a reference that names nothing answers Not Found. A dashboard on which no chart would run for its reader answers No Access with the doctypes its charts need. |
| permissions.roles-without-read | Saving a dashboard shared with roles first names each chosen role that can't read the doctypes its charts read, and what it needs; a second Save saves anyway. The user picker points to sharing by role for users it does not list. |
| permissions.no-access-names-roles | A dashboard a signed-in reader may not read names the roles it is shared with when they hold none of them, so they know which role to ask an admin for. |
| permissions.not-permitted-chart | A chart whose reader may not read a table, a permlevel column or a masked field it uses does not run, and its card names the doctypes it needs. |
| permissions.no-access-when-nothing-is-permitted | A dashboard on which every chart is Not Permitted answers No Access to a reader, naming the doctypes its charts need. A dashboard with some permitted charts, or one the caller may write, opens with all its charts. |
| permissions.card-says-it-is-scoped | A card names the reader's User Permissions that narrowed its rows. It also says so when a team's Table Restriction cut its rows, so a narrowed number is not read as the total. |
| permissions.view-sends-no-query | A reader of a chart or dashboard gets only what is needed to show it, never the operations, SQL or query behind it. |
| permissions.error-is-text | For every user, an error from the server shows the sentence the server refused with, as text and never as markup. |
| permissions.site-user-permissions | A site-database source applies the user's desk row and column permissions to what a query returns. |
| permissions.import-without-access | A user imports a workbook, query or chart file without access to the originals it was exported from. |
| permissions.malformed-request-refused | A request with a wrongly typed argument is refused with a message, not a crash. |
| permissions.get-keeps-no-write | A new endpoint accepts only POST unless it is listed to accept GET, and a test fails when an endpoint that accepts GET commits, enqueues a job before the commit or writes to DuckDB. |
| permissions.search-respects-access | A search over workbooks and columns returns only what the caller may read. |
| permissions.lineage-respects-access | A query's lineage names only the queries, charts and dashboards the caller may read, and does not walk through one they may not. |
| permissions.agent-profile-respects-access | A column an agent profiles, of a saved query or an unsaved pipeline, is refused every table, column and query the caller could not read through a saved query. |
| permissions.agent-verify-respects-access | Verifying a workbook runs and names only the queries, charts and dashboards the caller may read. |

## data-store

| Slug | Feature |
|---|---|
| data-store.import-table | An admin imports a source table into the data store and queries run against the copy. |
| data-store.import-row-limit | An admin caps how many rows an import copies. |
| data-store.sync-schedule | An admin sets a cron schedule on a stored table, and the table is imported when the schedule is due, counted from its last import. |
| data-store.import-concurrency | A site imports at most two due tables at once and starts the next as one ends, the longest waiting first; an import whose worker died frees its place after the job timeout. |
| data-store.killed-import-reason | An import whose worker was killed is marked failed, and its log says the worker stopped without finishing. |
| data-store.list | An admin browses the stored tables and searches them by name. |
| data-store.import-atomic | A failed import leaves the stored table as it was and no other table behind. |
| data-store.import-cursor | An incremental import's cursor describes what is in the store, not what a run intended. |
| data-store.import-script-sandbox | An import job's script reads Frappe data, calls its client and inserts into its table; it cannot write to the site, enqueue a job, call a method, send mail or register a commit hook. |
| data-store.failed-import-notice | A reader is told when a table's newest import failed, and nothing while one runs or a retry is queued. |
| data-store.write-lock | A write waits for readers to finish and gives up at a timeout. |
| data-store.read-lock | A read waits for a writer to release the store. A request waits a moment, holds no slot meanwhile, and is then answered busy, so the chart tries again; a background job waits longer. |
| data-store.unusable-table | A data store query that reads a table not yet stored, of an inactive source or missing from its source's table list, is refused with a message that names it, and no import is queued. |
| data-store.run-without-import | A run that asks not to import refuses a data store table that is not stored yet and names it, instead of reading an empty table and queuing its import. |
| data-store.division-by-zero | A division by zero returns null in the data store, as it does on the live connection. |
| data-store.cleanup-prunes-stale | The weekly cleanup drops a table no query has used, and keeps one used recently, nested, freshly imported or incremental. |
| data-store.cleanup-keeps-unexplained | The cleanup deletes only what it can rebuild and keeps an unexplained orphan. |
| data-store.memory-limit | Every DuckDB connection is held to its share of the server's memory and cores (cgroup aware, split among the data store slots), and a read to a share of the free disk for spilling, into a folder of its process's own, unless the site config sets `insights_duckdb_memory_limit`. |
| data-store.query-slots | A request that reads the data store holds one of the server's slots from opening the store until it ends, and gives it back when it fails. A gunicorn worker holds at most its even split of the slots. When every slot is held it waits a few seconds, then is answered busy with `Retry-After`, writes no Error Log row, and the chart tries again. Background jobs take no slot. |
| data-store.slot-pool | No one user, guest address or site holds every data store slot while another user or site reads, though one alone may; a slot a killed worker held comes back when its lease ends, and a changed slot count applies at once. |
| data-store.single-flight | Requests that ask the same query while it runs, from a reload, a second tab or another reader with the same rows, wait for that one run's answer instead of running it again, and hold no data store slot while they wait; a refresh joins a run in flight; if the run fails, each waiter runs it itself. |
| data-store.cancel | A chart's query stops when its reader leaves the dashboard, changes its filters or reloads the page: a data store query is interrupted and a live MariaDB query killed, and its slot is freed; a reader stops only their own requests. |
| data-store.request-cleanup | A request that does not use Insights does not load its data-source and analytics stack for connection cleanup, while Insights connections still close at the end of a request. |
| data-store.time-limit | A data store query stops at Max Execution Time, and before the web tier's timeout would kill its worker, with the message a live query gives; the connection runs the next query. |
| data-store.compaction | The store file is compacted without losing data, and small files are left alone. |
| data-store.spill-cleanup | The weekly cleanup drops the spill folders of processes that stopped without closing the store. |
| data-store.execution-log-retention | Log Settings clears query execution logs past the retention an admin sets; the 90-day default outlasts the cleanup's unused-table window. |
| data-store.execution-log-failures | A run that fails is kept in the query execution log with its error, and a Data Store read that a writer's lock refused is kept as Locked. |
| data-store.execution-log-cache | Each run's row in the query execution log says how it used the result cache: a miss, a forced run or a run with the cache off. An answer from the cache ran nothing and writes no row. |

## alerts

| Slug | Feature |
|---|---|
| alerts.create | A user creates an alert on a query with a name and a schedule. |
| alerts.condition | A user sets the condition, from the builder or as a custom expression, that triggers the alert. |
| alerts.message | A user writes the alert's message with field tokens. |
| alerts.email | An alert emails its recipients, inside or outside the site, with a reply-to that reaches the author and a body that names the alert and the site as text. |
| alerts.webhook | An alert posts a versioned payload to a webhook, token, when set, in the header, the text under `message` and `content`, rows capped and the cap declared. |
| alerts.thread | A line holding only `<!-- thread -->` splits an alert's message: a webhook gets the first part as `content` and each later part as one item of `thread`, and the send fails unless the receiver answers with `thread_messages` equal to the items sent. Email and Telegram send one message without the markers. |
| alerts.message-queries | An alert adds more queries of its workbook to its message, each under a name. Each runs once a send, as the user the alert runs as and checked as its own query is, and the message reads its rows as `queries.<name>.rows` and how many as `queries.<name>.count`. A message query that fails, or returns more than 100 rows, fails the send. |
| alerts.webhook-address-policy | A webhook reaches only a public https address, never a private or loopback one, even through rebinding or a proxy. |
| alerts.telegram | An alert sends to Telegram. |
| alerts.schedule | An alert runs on its frequency, or on a cron expression the save checks the scheduler can read. |
| alerts.test-send | A user sends an alert once as a test. |
| alerts.enable | A user enables or disables an alert, and the alert runs with the rows of whoever enabled it. |
| alerts.failed-run-recorded | A failed delivery records its run so it is not retried every tick. |

## settings

| Slug | Feature |
|---|---|
| settings.profile | A user edits their first and last name. |
| settings.week-start | An admin sets the weekday the week starts on and week ranges follow it. |
| settings.fiscal-year-start | An admin sets the fiscal year start, and fiscal years and quarters start on that day, in filters and in charts alike. |
| settings.demo-data | An admin sets up demo data and a demo workbook. |
| settings.demo-banner-dismiss | A user dismisses the demo data banner and it stays hidden. |
| settings.security-update-notice | An admin sees a sidebar notice while a newer Insights release fixes security issues. |
| settings.invite-users | An admin invites users by email; the link includes a key stored only hashed, and accepting signs in only a new account. |
| settings.desk-access | A user with an Insights role, invited or upgraded, is a desk user, so OAuth clients such as frappectl and the site's MCP accept them, and a migrate keeps it. |
| settings.users-list | An admin searches the user list by name or email. |
| settings.permissions-toggle | An admin turns team-based permissions on. |
| settings.allow-download | An admin allows or blocks downloads site-wide. |
| settings.team-manage | An admin renames a team, adds and removes members, and deletes it; the Admin team cannot be renamed or deleted. |
| settings.team-list | A user lists the teams they may read, and a user who may read none gets an empty list. |
| settings.data-store-enable | An admin enables the data store and sets its row and memory limits. |
| settings.color-scheme | A user switches between light and dark mode. |
| settings.log-out | A user logs out after a confirm. |
| settings.login | A user logs in with email and password and sees an error on failure. |
| settings.translations | The UI shows in the user's language, and every label the app ships reaches the translator. |

## upgrade

| Slug | Feature |
|---|---|
| upgrade.number-older-shapes | A Number chart saved before periods and per-reading comparisons existed reads the same as it did. |
| upgrade.chart-config-older-shapes | A chart saved in an older shape reads the same as it did, and opening it changes nothing its author stated. |
| upgrade.cached-queries-removed | The query documents charts once cached their query in are removed, unless something still reads them. |
| upgrade.older-grid-read | A dashboard arranged before the grid row changed keeps the pixels it covered. |
| upgrade.older-export-imports | A workbook exported before names became strings still imports, and one Insights before v3.50 exported lands on the new grid with a cell per Number reading. |
| upgrade.duplicate-folder-titles | Folders of one type that shared a title in a workbook before titles were unique are numbered apart, the way a new folder is. |
| upgrade.v2-block | Updating a site that used Insights v2 in the last 30 days stops while a v2 dashboard it used is not migrated, and the message counts them and names the ways out. A v2 query outside any dashboard does not block, since the migrator copies dashboards only. A site whose used v2 dashboards are all migrated, or that sets `insights_allow_legacy_v2_upgrade`, updates. |
| upgrade.users-welcomed | A user of Insights before v3.50 sees the upgrade wizard open by itself after the upgrade until they finish or skip it, and a user new to Insights v3.50 never does. Closing it puts it away for that visit. |
| upgrade.attention-items | What the upgrade could not carry over waits as an item: an admin sees every item, anyone else only their own, open or closed, and either dismisses or reopens it. |
| upgrade.attention-fix | An item's Fix applies its fix with the user's own permission on what the item names: it deletes a template copy while nobody has changed it since the upgrade. |
| upgrade.wizard | The upgrade wizard walks a user of Insights before v3.50 through what is new that they can do, how sharing changed, and one step per group of their items, one item at a time; a step with nothing in it is left out, and the sidebar card counts the items left to review and resumes where they left. Its card pages through every item of the step, done or not, and Undo opens a done one again. An admin gets no step for a note addressed to someone else. Items no step holds go to Good to Know: a user's own, and for an admin also those addressed to no one, such as changes to Administrator's work. |
| upgrade.desk-links | The upgrade wizard offers a desk link only to a reader who may make the item's fix there: a user's form to whoever may set roles, User Permissions to whoever may create one, any other form to whoever may read it. |
| upgrade.item-sentences | Each upgrade item reads as a sentence that names the people, documents and doctypes it is about, from names its patch stored, and ends in what its reader does about it; it says "you" only to the person it is about. |
| upgrade.owners-keep-access | After the upgrade, a user who made a query, chart, dashboard or alert in a workbook that does not name them can edit the workbook, and an admin is told who was added. |
| upgrade.member-shares-kept | After the upgrade, a user a query, chart, dashboard, alert or folder was shared with keeps that access through a share of its workbook. A share with everyone is removed, not widened, and an admin is told about each. |
| upgrade.copied-sources-reported | After the upgrade, the owner of a workbook that got a copy of another workbook's query is told when the copy needs its variable values entered. A query left in a deleted workbook is skipped. |
| upgrade.older-restrictions-read | A Table Restriction written with ibis's `_.column` restricts rows by that column after the upgrade. |
| upgrade.site-data-follows-desk | After the upgrade, an admin sees each user who lost site rows a team gave them, and each Table Restriction on a site table that stopped applying, with the desk fix for each. |
| upgrade.charts-draw-as-before | A chart saved on Insights before v3.50 draws as it did: a Bar stacks, a Line does not, a Donut shows as many slices before Others, and a Number card keeps its unit and the date it grouped by. What cannot be kept is listed for the chart's owner. |
| upgrade.dashboard-filters-apply-as-before | A date range default Insights before v3.50 stored as text and never applied is removed, so the dashboard opens on the rows it showed, and its owner is told the range. |
| upgrade.expression-column-reads | An expression from Insights before v3.50 that read a column named like a backend attribute, such as `t2.source`, reads it as `t2['source']` after the upgrade. One that calls a table method an expression may no longer call is listed for its owner. |
| upgrade.public-links-keep-rows | After the upgrade, a public chart another user published keeps showing that user's rows: the publisher becomes its owner and it runs as its owner. Only when the user it runs as can't read its tables is anyone told: its item says readers see Not Permitted and names the doctypes that user needs. |
| upgrade.alerts-keep-running | After the upgrade, an alert whose enabler may not edit its workbook runs as the workbook's owner instead of stopping, and nobody is told, as it sends what it sent. One nobody may run is reported before it stops. |
| upgrade.template-links-open | A link to an old Insights template opens the site's copy of it, else the standard workbook that replaced it, else the workbooks list. |
| upgrade.left-to-do-reported | After the upgrade, an admin sees what Insights v3.50 cannot carry over for them: team grants that no longer let members edit, public charts whose owner can no longer run them, scripts that use names the sandbox refuses, code only admins may change, template copies a standard workbook replaces, and a blank Fiscal Year Start. An author sees the items about their own work. |

## tooling

| Slug | Feature |
|---|---|
| tooling.request-imports | Opening another Frappe app leaves Insights' analytics libraries unloaded until they are needed. |
| tooling.workbook-skill-verify | The workbook skill's verify step reads a chart config the way the app does, so an agent authoring over the API is told what it got wrong. |
| tooling.feature-coverage | The coverage table is generated from the `@feature` directives on the tests, and CI fails when a test has none or names a slug the feature list does not. |
| tooling.e2e-seeding | An e2e test gets a seeded workbook, chart and viewer over REST before the browser opens. |
| tooling.query-lineage | An agent asks for a query's lineage in one call: the queries and tables it reads, through every hop, and the queries, charts, dashboards and filter links that read it. |
| tooling.agent-run-unsaved-query | An agent runs a pipeline without saving a query, through the method the Builder runs an unsaved query with, and gets a page of its rows. |
| tooling.agent-profile-column | An agent profiles a column of a saved query or an unsaved pipeline in one call: row, null and distinct counts, range, most frequent values, and coverage per value of another column. Both columns are exact result column names. The answer is cached for 10 minutes unless forced, and a Data Store table that is not stored fails the call, never queues an import. |
| tooling.agent-verify-workbook | An agent verifies a workbook in one call: every query and chart runs, every dashboard item names a chart the agent may read and every filter link resolves, and each dashboard's charts render with the filters it has of those given. A chart on a query that reads a table not stored is reported so and not run, a given filter no dashboard has is an error, and a chart sort its result has no column for is named, failing the chart only when it has a limit. |

## telemetry

| Slug | Feature |
|---|---|
| telemetry.defaults | Every event includes the app version and the site's entry cohort. |
| telemetry.share-granted | Granting access to a workbook, dashboard or chart records one event naming the object and who received it. |
| telemetry.daily-activity | Opening a workbook or viewing a dashboard records at most one row per user per day. |
| telemetry.query-failed | A refused or failed run records its error kind and interface, never its SQL or column names. |
| telemetry.site-scan | A daily scan reports the site's profile, query shapes and table fit as three events, each under Pulse's size cap. |
| telemetry.row-estimate | The scan stores a catalog row estimate on each queried table, off the query path, and skips a source that does not answer. |
| telemetry.standard-names-only | Only standard doctypes and apps leave the site by name; custom ones are counted. |
| telemetry.source-outcomes | Connecting, testing and importing a source records its type and outcome, never its credentials or SQL. |
