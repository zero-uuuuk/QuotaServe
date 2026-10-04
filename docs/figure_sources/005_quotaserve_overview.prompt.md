# Figure 5 generation

## Editable vector version

The [SVG](../figures/005_quotaserve_overview.svg) reconstructs the current PNG using editable text, shapes, formulas, and connectors. The [generator](005_quotaserve_overview.py) embeds local font subsets for consistent rendering. The PNG remains the original imagegen output.

Generated with the built-in imagegen tool by editing the existing Figure 5. The final figure preserves the application boxes, serving pipeline, three colored policy modules, block illustrations and legend. It retains the quota equation and eligibility inequality, uses four eviction rows, and distinguishes policy state from selected-block output. KV read/write uses a double-headed connection to the storage area.

## Latest revision: connector wording

Replace only the Scheduler-to-Demand-Tracker label with two lines "Request events" / "and KV usage", and the Demand-Tracker-to-Block-Accounting label with two lines "Session–block mapping" / "and expiration". Preserve the existing layout, formulas, arrows, colors, and all other content.

## Previous revision: compact eviction wording

The repeated per-row unreferenced-block wording was replaced with one shared footer. The four numbered row boxes, central formulas, and revised arrows are retained. Applied with the built-in imagegen tool after the prompt sequence below.

Use case: precise-object-edit. Edit ONLY the orange Eviction Controller panel in this existing QuotaServe paper figure. The user dislikes the repetitive phrase "unreferenced cached blocks" in each row and wants the earlier compact wording style restored. Preserve all other pixels/content as closely as possible: all other modules, formulas, headings, labels, colors, arrows, especially the bidirectional KV line around the bottom, and bottom accounting/legend.

Orange panel must have EXACTLY FOUR white inset boxes, not five. Compact their heights slightly to make room for one shared condition at the bottom INSIDE the orange panel.
Box 1: "1. Uncached free block"
Box 2: "2. Expired-session cache: LRU"
Box 3: two lines:
"3. Eligible apps: n_i + 1[i = a] > q_i"
"Oldest LRU block among eligible apps"
Use the same properly typeset n_i, q_i subscripts and indicator expression as the input. The second line belongs INSIDE the SAME box 3, no separate fifth box.
Box 4: "4. If no eligible block: global LRU"

Below those four boxes, inside the orange panel, write exactly once:
"Only unreferenced cached blocks are evictable"
This is a plain footer sentence, not a fifth inset box. This is the ONLY occurrence of the word unreferenced in the entire panel. Remove "LRU over unreferenced cached blocks" and "Unreferenced cached blocks only" from all individual rows. Keep title "Eviction Controller". Keep font size readable, balanced whitespace, original pale orange fill and thin black outlines. Do not change the panel's outer location/size or connector endpoints. No other edits anywhere in the image.

## Prompt sequence

### Initial diagram edit

Use case: precise-object-edit. Asset: Figure 5 of an academic systems paper. Input image is the EDIT TARGET. Refine this existing diagram, retaining its appearance very closely: the same three application boxes, dashed LLM Serving Instance boundary, gray API Server / Scheduler / Model Executor pipeline, blue Demand Tracker, green Quota Allocator, orange Eviction Controller, and bottom Shared KV Cache and Block Accounting with colored solid/hatched/blank blocks and legend. Preserve the pale blue/green/orange/purple palette, crisp thin black outlines, bold condensed sans-serif headings, white inset rows, orthogonal connectors, and landscape composition. Produce a high-resolution legible figure, approximately 3:2. Allow modest extra spacing to fit labels; do not redesign it.

Simplify mathematical content: remove the quota equation and the indicator inequality. Retain only short symbol labels d_s, T_i, q_i, n_i, F_i, Z rendered with proper subscripts. No dense formulas.

Demand Tracker: exactly four inset rows:
1. "Track queued, running, idle sessions"
2. "Latest session footprint: d_s"
3. "EWMA: footprint and think time"
4. "Expire idle sessions after T_i"

Quota Allocator: exactly four inset rows:
1. "Sum observed session footprints"
2. "Estimate unobserved session footprints"
3. "Scale total demand to cache capacity"
4. "Round to block quotas: q_i"

Eviction Controller: EXACTLY FOUR white inset row boxes, numbered 1 through 4. Use two centered text lines inside rows 2, 3, 4 if necessary. No fifth row and NO separate unreferenced-block footnote.
Row 1: "1. Use an uncached free block"
Row 2, line 1: "2. Expired-session cache"
Row 2, line 2: "LRU over unreferenced cached blocks"
Row 3, line 1: "3. Apps over quota after allocation"
Row 3, line 2: "LRU over unreferenced cached blocks"
Row 4, line 1: "4. Fallback: global LRU"
Row 4, line 2: "Unreferenced cached blocks only"
All four rows fit comfortably within the orange module. Do not add a separate Oldest LRU row or any inequality.

Connectors: preserve all existing logical connections, but use these precise labels and arrow directions.
- Applications merge into API Server, one-way, label "Requests + application_id + session_id".
- API Server -> Scheduler, one-way.
- Scheduler -> Model Executor, one-way, label "Execute".
- Scheduler -> Demand Tracker, one-way, label two lines "Request events" / "and KV usage".
- Demand Tracker -> Quota Allocator, one-way, label "Session demand".
- Quota Allocator -> Eviction Controller, one-way, label q_i.
- Scheduler -> Eviction Controller, one-way, label "Allocation request: app a".
- Demand Tracker -> bottom Block Accounting, one-way downward, label two lines "Session–block mapping" / "and expiration".
- Bottom Block Accounting -> Eviction Controller, one-way UP, label two lines "Occupancy + candidates" / "(n_i, F_i, Z)".
- Eviction Controller -> bottom Block Accounting, a SEPARATE one-way DOWN connector, label "Selected block". Do NOT merge these two opposite connectors into one.
- Model Executor <-> Shared KV Cache, a clearly BIDIRECTIONAL orthogonal connector with arrowheads at BOTH endpoints, label "Read / write KV". Connect it to the KV storage portion of the bottom box (colored blocks), not the accounting text. Route it through free margin space without crossing text or other connections. Extra bottom/right whitespace may be used if necessary.
Do NOT add a Block Accounting -> Demand Tracker arrow.

Bottom box: retain the heading "Shared KV Cache and Block Accounting". Retain the left colored block illustrations and the legend "Solid: in use", "Hatched: cached / evictable", "Blank: free". Keep the vertical divider and right accounting text:
"n_i: resident blocks"
"F_i: evictable cached blocks"
"Z: expired-session candidates"
"Session-block references"
"Per-application LRU queues"
Remove the previous B and a footer key to make room for Z. Everything must remain readable with clear arrow endpoints, no crossing labels, no clipped text, no added metrics or decorations.

### KV connector refinement

Edit this image with a SINGLE focused connector correction. Preserve absolutely all text, module boxes, four-row policy contents, colors, typography, legend, other arrows and arrangement. The rightmost "Read / write KV" connection is currently malformed: it has an extra downward-pointing arrowhead halfway down near its text. Replace this connection with ONE continuous orthogonal double-headed connector, with EXACTLY TWO arrowheads: one at the bottom boundary of Model Executor pointing upward into Model Executor, and one at the KV CACHE STORAGE boundary pointing into that storage box. No arrowheads at bends or next to labels.

To make the cache endpoint unambiguous, route the line from the Model Executor bottom down the far-right whitespace, below the bottom edge of the shared cache box, then left through a clear lower margin, then up into the BOTTOM edge of the LEFT storage/colored-block portion of the Shared KV Cache and Block Accounting box. The upward endpoint into the storage portion must be LEFT of the vertical divider separating accounting text. Keep line outside boxes except for its endpoints, do not cross any text or legend. Expand the lower white margin and dashed instance boundary slightly if needed to fit this clean return route. Put "Read / write KV" beside the far-right vertical section, leaving it unbroken and readable. Do not connect to the right accounting text edge. Remove the old right-edge cache connector and all its extra arrowheads. Other arrows unchanged, especially the two separate Occupancy + candidates UP and Selected block DOWN arrows. Original academic figure style, no new text, no new boxes.

### Conditional scaling label refinement

Edit only ONE text row in the supplied image: in the green Quota Allocator module, replace "Scale total demand to cache capacity" with the exact text "Scale down if demand exceeds capacity". This is important: quotas are reduced only when the total demand exceeds capacity, never scaled up to fill unused capacity. Keep this text readable and centered in the existing row; slightly reduce only its font size if necessary. Preserve EVERY other text, row, shape, color, arrow, line, layout, and legend exactly, including the bidirectional read/write connector routed below the bottom box with its two endpoint arrowheads. No other modifications.

### Final revision: restore the core formulas

Edit the supplied academic QuotaServe architecture figure. The user says the equations were reduced too much. Restore ONLY the two central policy formulas and the EWMA variable labels, while preserving the improved four-row Eviction Controller, exact arrow topology (including the bidirectional KV connector routed below the cache box), colors, typography, all other text, blocks, and layout. Do not return to five eviction rows or add a footer.

Green Quota Allocator inset rows, exactly four:
1. "Aggregate session demand: w_i"
2. "Total block demand: W"
3. Proper typeset equation: q-hat_i = w_i · min(1, B/W). Use a real hat over q and subscript i; real subscripts for w_i.
4. "Round to block quotas: q_i"

Orange Eviction Controller: retain exactly four numbered row boxes and all their current text except row 3. Replace row 3's first line with:
"3. Eligible apps: n_i + 1[i = a] > q_i"
Typeset n_i and q_i with subscripts, and 1[i=a] as the indicator function (bold 1). This whole eligibility equation must fit legibly on one line.
Row 3 second line stays exactly "LRU over unreferenced cached blocks".
Rows 1,2,4 unchanged.
Do NOT add a standalone Oldest LRU row or a separate unreferenced-cache footnote.

Blue Demand Tracker: keep four rows. Change only row 3 to "EWMA: footprint D_i, think time G_i", typeset subscripts. Other rows stay unchanged.

In the bottom right accounting legend, add the short key "B: total KV blocks" below "Per-application LRU queues", using existing whitespace with balanced line spacing. Preserve n_i, F_i, Z and session-block references labels. Keep all other components and connectors exactly as they are. Crisp readable math and type, same academic diagram style.
