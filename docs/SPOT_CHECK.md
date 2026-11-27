# NFR-5 Spot Check

NFR-5 asks a person to read a sample of real notices and compare them with what the AI extracted. Every disagreement is recorded and corrected. This sheet covers six of the 23 sample notices, chosen to include the hard cases: a six-month date range, a notice with no UPC, a long lot list, the notice with the highest unread share, a 13-digit code, and a list of dates.

**How to fill it in.** Read each notice's text, then check each extracted value against it. Most values come from the CODES line; some come from the PRODUCT or REASON lines. In the last column, write Y if the value is right or N if it is wrong. Under **Missed**, list anything in the CODES line that is a product code, lot, date or pack size but has no row. Then fill in the summary at the bottom.

The values below come from replaying Claude's answers of November 12, 2026 (prompt p1).


## F-0609-2015, Oasis Brands, Inc

**Notice text:**

```
PRODUCT: Crema GuateLinda (Guatemalan Style Cream) in individually soft poly/plastic bags labeled in part: Lacteos Santa Martha Crema GuateLinda Guatemalan Style Cream Net WT 1 LB (16 oz)
CODES: UPC 635349 000390  Best By dates: 07/01/14 thru 12/31/14
REASON: Virginia State (VDACS) found Listeria monocytogenes in Lacteos Santa Martha Quesito Casero Fresh Curd (Best by 9/27/14), FDA made an inspection, were the environmental samples collected came up positive also for Listeria monocytogenes, also the Oasis Brands Inc. sent finish products samples to a private lab, the Lacteos Santa Martha Cuajada en Hoja Queso Casero Hecho a Mano Fresh Curd (Best By dates of 10/18/14 and 11/25/14) came also positive for Listeria monocytogenes.  Oasis Brands Inc.  is voluntarily recalling ALL their Lacteos Santa Martha brand products manufactured that are within expiration date.
```

| Type | Extracted value | From the notice text | Right? Y or N |
|:--|:--|:--|:--|
| product_name | Crema GuateLinda (Guatemalan Style Cream) | `Crema GuateLinda (Guatemalan Style Cream)` | Y |
| brand | Lacteos Santa Martha | `Lacteos Santa Martha` | Y |
| pack_size | 1 LB (16 oz) | `Net WT 1 LB (16 oz)` | Y |
| upc | 635349000390 | `635349 000390` | Y |
| date_range | 2014-07-01/2014-12-31 | `07/01/14 thru 12/31/14` | Y |
| product_name | Quesito Casero Fresh Curd | `Quesito Casero Fresh Curd` | Y |
| date | 2014-09-27 | `9/27/14` | Y |
| product_name | Cuajada en Hoja Queso Casero Hecho a Mano Fresh Curd | `Cuajada en Hoja Queso Casero Hecho a Mano Fresh Curd` | Y |
| date | 2014-10-18 | `10/18/14` | Y |
| date | 2014-11-25 | `11/25/14` | Y |

**Listed as unread:** nothing

**Missed:** Nothing.

**Note on scope.** The REASON line says the firm is recalling "ALL their Lacteos Santa Martha brand products" within date. The extraction captured the three products named, not every product of the brand, so a store holding another Lacteos Santa Martha product would not be flagged. This is a limit of reading named codes, not a wrong value.


## F-0865-2017, Magic Gourmet Trading Inc

**Notice text:**

```
PRODUCT: Koi Palace Mini Moon Cake: Single Box - Mini Oolong Tea Paste  Unit Size 1/2 lb. and 1/4 lb. in circular box (1 piece) and rectangular boxes (4, 6 or 8 pieces).
CODES: FG-M1MOT-UW  Best by Nov 1, 2016.
REASON: Mooncake products, manufactured and distributed by Magic Gourmet Trading, Inc. of Milbrae, CA did not have adequate product labeling, including ingredient statements and allergen declaration. Undeclared ingredients include wheat, peanut oil.
```

| Type | Extracted value | From the notice text | Right? Y or N |
|:--|:--|:--|:--|
| brand | Koi Palace | `Koi Palace` | Y |
| product_name | Mini Moon Cake: Single Box - Mini Oolong Tea Paste | `Mini Moon Cake: Single Box - Mini Oolong Tea Paste` | Y |
| pack_size | 1/2 lb. | `1/2 lb.` | Y |
| pack_size | 1/4 lb. | `1/4 lb.` | Y |
| pack_size | 1 piece | `1 piece` | Y |
| pack_size | 4, 6 or 8 pieces | `4, 6 or 8 pieces` | Y |
| other_code | FG-M1MOT-UW | `FG-M1MOT-UW` | Y |
| date | 2016-11-01 | `Nov 1, 2016` | Y |

**Listed as unread:** nothing

**Missed:** Nothing.


## H-0088-2025, Carley's Inc.

**Notice text:**

```
PRODUCT: Carley s Soft Baked Iced Lemon Cookies, 5.34oz Plastic Tray, clear film overwrap w/ Label, 12 units per case
CODES: UPC Code: 7 40235 50011 0 Exp Date-Lot Code 01726-040225 11245-012825 031026-051425 061925-082324 080525-100924 081725-102124 091025-111424 061925-082324 112425-012825
REASON: Product has a misbranded Yellow Color.  Identified on label at  Artificial Yellow Color , and it should be identified as  FD&C Yellow #5
```

| Type | Extracted value | From the notice text | Right? Y or N |
|:--|:--|:--|:--|
| brand | Carley s | `Carley s` | Y |
| product_name | Soft Baked Iced Lemon Cookies | `Soft Baked Iced Lemon Cookies` | Y |
| pack_size | 5.34oz | `5.34oz` | Y |
| pack_size | 12 units per case | `12 units per case` | Y |
| upc | 740235500110 | `7 40235 50011 0` | Y |
| lot | 01726-040225 | `01726-040225` | Y |
| lot | 11245-012825 | `11245-012825` | Y |
| lot | 031026-051425 | `031026-051425` | Y |
| lot | 061925-082324 | `061925-082324` | Y |
| lot | 061925-082324 | `061925-082324` | Y |
| lot | 080525-100924 | `080525-100924` | Y |
| lot | 081725-102124 | `081725-102124` | Y |
| lot | 091025-111424 | `091025-111424` | Y |
| lot | 112425-012825 | `112425-012825` | Y |

**Listed as unread:** `01726-040225`, `11245-012825`

**Missed:** Nothing. The lot 061925-082324 appears twice because the notice lists it twice.


## H-0366-2026, D. Coluccio & Sons Inc.

**Notice text:**

```
PRODUCT: Sapori Amaretti Almonds 175 g Cookies
CODES: Lot L355122 1 - Best Before Date: 02.05.2026 LotL355246 1 - Best Before Date: 03.09.2026
REASON: Contains elevated levels of hydrocyanic acid
```

| Type | Extracted value | From the notice text | Right? Y or N |
|:--|:--|:--|:--|
| brand | Sapori | `Sapori` | Y |
| product_name | Amaretti Almonds Cookies | `Amaretti Almonds 175 g Cookies` | Y |
| pack_size | 175 g | `175 g` | Y |
| lot | L355122 1 | `Lot L355122 1` | Y |
| lot | L355246 1 | `LotL355246 1` | Y |

**Listed as unread:** `02.05.2026`, `03.09.2026`

**Missed:** The two best-before dates, `02.05.2026` and `03.09.2026`, were not extracted as dates. Claude put them in its unread list instead. The format is also ambiguous: the product is Italian, so day-month (2 May and 3 September 2026) is likely, but month-day would read February 5 and March 9.


## H-0417-2026, BHARAT BAZAR

**Notice text:**

```
PRODUCT: SOMA KITCHEN NATURAL ASAFOETIDA Net Wt. 4 oz (0.25 lb) Product of India Manufactured for and Imported by: Bharat Bazar, Fremont, CA 94539 Use by : JULY-2027 Lot : NATL/ASFTP/G/24 (BB/ASFTP/G/24) UPC : 4 973993 173586 Ingredients :- Natural Hing
CODES: Use by : JULY-2027 Lot : NATL/ASFTP/G/24 (BB/ASFTP/G/24) UPC : 4 973993 173586
REASON: Undeclared wheat.
```

| Type | Extracted value | From the notice text | Right? Y or N |
|:--|:--|:--|:--|
| brand | SOMA KITCHEN | `SOMA KITCHEN` | Y |
| product_name | NATURAL ASAFOETIDA | `NATURAL ASAFOETIDA` | Y |
| pack_size | 4 oz (0.25 lb) | `Net Wt. 4 oz (0.25 lb)` | Y |
| date | 2027-07 | `Use by : JULY-2027` | Y |
| lot | NATL/ASFTP/G/24 | `Lot : NATL/ASFTP/G/24` | Y |
| lot | BB/ASFTP/G/24 | `(BB/ASFTP/G/24)` | Y |
| upc | 4973993173586 | `UPC : 4 973993 173586` | Y |

**Listed as unread:** `JULY-2027`

**Missed:** Nothing. `JULY-2027` was extracted and also listed as unread; the unread list is not used for the NFR-5 measure.


## H-0552-2026, Uncle Ray's LLC

**Notice text:**

```
PRODUCT: Lowes Foods sour cream and onion flavored potato chips, 8oz. bag, UPC 7 41643 05576 6, 9 retail units per case
CODES: 21FEB2026, 28FEB2026, 12MAR2026, 19MAR2026, 02APR2026, 01JUL2026, 15JUL2026, 01OCT2026, 22OCT2026, 19NOV2026, 09DEC2026
REASON: Inaccurate nutritional data in Nutrition Facts including but not limited to, understated sodium content. Undeclared ingredients including but not limited to, monosodium glutamate.
```

| Type | Extracted value | From the notice text | Right? Y or N |
|:--|:--|:--|:--|
| brand | Lowes Foods | `Lowes Foods` | Y |
| product_name | sour cream and onion flavored potato chips | `sour cream and onion flavored potato chips` | Y |
| pack_size | 8oz | `8oz. bag` | Y |
| upc | 741643055766 | `7 41643 05576 6` | Y |
| pack_size | 9 retail units per case | `9 retail units per case` | Y |
| date | 2026-02-21 | `21FEB2026` | Y |
| date | 2026-02-28 | `28FEB2026` | Y |
| date | 2026-03-12 | `12MAR2026` | Y |
| date | 2026-03-19 | `19MAR2026` | Y |
| date | 2026-04-02 | `02APR2026` | Y |
| date | 2026-07-01 | `01JUL2026` | Y |
| date | 2026-07-15 | `15JUL2026` | Y |
| date | 2026-10-01 | `01OCT2026` | Y |
| date | 2026-10-22 | `22OCT2026` | Y |
| date | 2026-11-19 | `19NOV2026` | Y |
| date | 2026-12-09 | `09DEC2026` | Y |

**Listed as unread:** nothing

**Missed:** Nothing.


## Summary

| Checked by | Date | Values checked | Wrong | Missed | What was done about each |
|:--|:--|:--|:--|:--|:--|
| Cody Graham | November 27, 2026 | 60 | 0 | 2, both on H-0366 | Recorded here and in the report as a known extraction limit. The two dates stay visible to the manager, because unread text is shown verbatim on the notice page (FR-3), and the matcher still matches that notice on brand and product name. Fixing it means a prompt change, which NFR-11 requires to be versioned and re-checked against this sample. |
