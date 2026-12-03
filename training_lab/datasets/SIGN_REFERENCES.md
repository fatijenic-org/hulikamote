# Philippine road sign references (for the sign finder)

Real DPWH road sign diagrams from Wikimedia Commons (category *Diagrams of road signs of the Philippines*), downloaded by
`training_lab/scripts/fetch_ph_sign_refs.py` into `training_lab/datasets/_downloads/ph_sign_refs/` (not committed). They are clean
pictures, not CCTV photos: use them to look at the real design, and to paste signs onto road pictures for training. They do not
replace real photos from the cameras.

Codes follow the DPWH Road Signs and Pavement Markings Manual (see Wikipedia: *Road signs in the Philippines*).
Licence of each file is on its Commons page; 'Public domain' = Government of the Philippines work, 'CC BY-SA 4.0' needs attribution and share-alike.

| Code | Meaning | Overlay class it matches | Licence |
|---|---|---|---|
| R1-1 | Stop | stop_sign | Public domain (downloaded) |
| R1-2 | Give way | - | Public domain (downloaded) |
| R2-1 | No turns | - | Public domain (downloaded) |
| R3-1 | No entry for all vehicles | - | Public domain (downloaded) |
| R3-13 | No right turn | no_right_turn | Public domain (downloaded) |
| R3-14 | No left turn | no_left_turn | Public domain (downloaded) |
| R3-15 | No U-turn | - | Public domain (downloaded) |
| R3-2 | No entry for cars | - | Public domain (downloaded) |
| R3-3 | No entry for jeepneys | - | Public domain (downloaded) |
| R3-4 | No entry for bicycles | - | Public domain (downloaded) |
| R3-5 | No entry for motorcycles | no_motorcycles | Public domain (downloaded) |
| R3-6 | No entry for tricycles | no_tricycles | Public domain (downloaded) |
| R3-7 | No entry for buses | - | Public domain (downloaded) |
| R3-8 | No entry for trucks | no_trucks | Public domain (downloaded) |
| R3-9 | No entry for vehicles with trailer | - | Public domain (downloaded) |
| R5-10 | Do not block intersection | keep_clear | Public domain (failed: too many requests) |
| R5-1P | No parking (Bawal pumarada) | sign | Public domain (downloaded) |
| R5-1S | No parking | sign | Public domain (downloaded) |
| R5-2P | No parking, loading only | - | CC BY-SA 4.0 (downloaded) |
| R5-3C | No parking, tow-away zone | sign | Public domain (downloaded) |
| R5-3P | No parking anytime | sign | Public domain (downloaded) |
| R5-4B | Loading zone | - | Public domain (downloaded) |
| R5-4C | Loading and unloading zone | - | Public domain (downloaded) |
| R5-5 | No waiting anytime | - | Public domain (downloaded) |
| R5-5A | No waiting | - | CC BY-SA 4.0 (downloaded) |
| R5-6 | No loading and unloading anytime | no_loading | Public domain (downloaded) |
| R5-6A | No loading and unloading (Bawal magsakay at magbaba) | no_loading | CC BY-SA 4.0 (downloaded) |
| R5-7 | No loading unloading anytime | no_loading | CC BY-SA 4.0 (failed: too many requests) |
| R5-8 | No stopping anytime | - | Public domain (downloaded) |
| R5-9A | No parking, public utility bus stop | - | Public domain (downloaded) |
| R5-9B | No parking, public utility jeepney stop | - | Public domain (downloaded) |
| R5-9C | No parking, public utility jeepney stop | - | Public domain (downloaded) |
| R6-10 | Bicycles lane | bicycle_only | Public domain (downloaded) |

## Not found as Philippine standard signs

Bus lane, PUV lane and motorcycle lane boards (our `bus_only`, `puv_only`, `motorcycle_only`) have no DPWH code in the Commons set; they are
local (MMDA / LGU) boards. Collect real photos of them from your own cameras.

## Public sets to look at (need an account or a key, so not downloaded)

- Street Sign Set, Hugging Face (CC BY 4.0, YOLO labels, 63 classes, not Philippine)
- Roboflow Universe traffic sign projects (licence differs per project; export as YOLO needs an API key)
- Mapillary Traffic Sign Dataset (street photos, many countries incl. Philippines; account needed, licence CC BY-NC-SA)
- TT100K (Chinese signs, CC BY-NC 2.0, non-commercial)
