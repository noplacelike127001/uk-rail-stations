# uk-rail-stations

UK National Rail stations by region, built monthly from DfT NaPTAN/NPTG data (OGL), for the Homarr rail departures widget.

Every station in Great Britain that has a CRS code (the three-letter code used by National Rail, e.g. `TWI` for Twickenham), grouped by region, in a shape that dropdowns can use directly.

## Files

| File | What it holds |
|---|---|
| `data/regions.json` | The list of regions, e.g. `{"value": "london", "label": "London (346 stations)"}`, plus `all` for the whole of Great Britain |
| `data/stations/<region>.json` | Stations in one region: `[{"value": "TWI", "label": "Twickenham"}, ...]`, sorted by name |
| `data/stations/all.json` | Every station in Great Britain, same shape |
| `data/stations.csv` | Full table: CRS code, name, region, area (county), district, latitude, longitude |
| `last-checked.json` | When the list was last checked, station counts, and whether anything changed |

Direct links (no key needed), for example:

- `https://raw.githubusercontent.com/ellanaj/uk-rail-stations/main/data/regions.json`
- `https://raw.githubusercontent.com/ellanaj/uk-rail-stations/main/data/stations/london.json`

## How it stays up to date

A GitHub Action (`.github/workflows/update-stations.yml`) runs on the 1st of every month, and can be started any time from the Actions tab with **Run workflow**. It:

1. downloads the official Department for Transport data: NaPTAN rail stations (ATCO area 910) and the NPTG gazetteer;
2. builds the files above (station names are cleaned, duplicate entries for the same station are merged, and two different stations that share a name get their code added, e.g. `Whitechapel (WHX)`);
3. runs sanity checks (at least 2,000 stations, every region filled, known stations such as Twickenham in the right region). **If any check fails, nothing is changed**, so a bad download never replaces good data;
4. commits the result. `last-checked.json` is updated on every run, so the repository always shows when it was last checked.

The script uses only the Python standard library: `python3 scripts/build_stations.py`.

## Homarr widget

`homarr/uk-rail-departures.json` is a Homarr 2.x custom widget (schema `homarr-custom-widget-v2`) that shows live departures with searchable **From** and **To** station pickers that show names only and reload the board as soon as you pick.

What each train shows:

- departure time, destination and a status badge (**On time**, **+N min** late in orange, red from 15 minutes, **Cancelled**);
- platform, operator and number of coaches;
- with a To station: arrival time and journey length (**Arr 21:04 · 23 min**), plus a **Fastest to …** line at the top of the board;
- **Leave in N min**, using your walking time to the station (set in the widget settings; the board also skips trains you could not reach in time);
- delay or cancellation reasons;
- calling points in a **Next: Richmond 20:45 · 4 stops ▸** strip that opens the full list of stops.

An optional **Disruptions** tab (switched on in the widget settings) shows current disruptions for the From station with category, severity and dates, plus station messages. Above the departures, one line says how many disruptions there are at the From station. Departures are loaded separately, so if the Disruptions API is unavailable the trains still show.

Every extra (pickers, Disruptions tab, station messages, reasons, leave-in, coaches, collapsed calling points) has its own on/off switch in the widget settings.

To use it:

1. Get a free account on the [Rail Data Marketplace](https://raildata.org.uk) and subscribe to **Live Departure Board** (Rail Delivery Group).
2. In Homarr: **Management → Custom Widgets → Import**, choose `uk-rail-departures.json`.
3. Enter your Rail Data Marketplace consumer key in the source called *RDM Live Departure Board*. The station list source needs no key.
4. Add the widget to a board and choose a **Region** in its settings, then the default From and (optional) To stations.
5. Optional: to use the Disruptions tab, subscribe to **NationalRail Disruptions API** (Rail Delivery Group) on the Rail Data Marketplace, enter that product's own consumer key in the source called *RDM Disruptions API*, and turn on **Show Disruptions tab** in the widget settings.

### Limitations

- **Region is required.** Pick the region you travel in. You can only pick stations from that region in the widget, but the board still shows every train and destination.
- **All of Great Britain** is available as a region but is a much bigger list (about 2,600 stations, around 130 KB), so it is slower to load and search. Regional lists are 3–25 KB.
- **Disruptions** times are shown exactly as National Rail sends them (UK local time, no time zone in the data). Cleared disruptions are hidden, and a notice that National Rail sends twice is shown once.
- **Live boards only:** the Live Departure Board covers roughly the next two hours from now. It cannot show other dates or a full timetable.
- **Station data is refreshed monthly**, so a brand-new station can take up to a month to appear (or run the workflow by hand).
- A very small number of stations (for example Windsor & Eton Central and Riverside) point to a place missing from the gazetteer; they are placed in the region of the nearest station. These are listed in `last-checked.json`.
- Codes in the DfT data that have no map location are left out. They are extra Elizabeth line codes (for example `LSX` Liverpool Street, `PDX` Paddington) that the Live Departure Board rejects; the main station (`LST`, `PAD`) is listed instead. They are listed in `last-checked.json`.
- Some heritage or special stations have codes that the Live Departure Board does not serve; picking one shows no trains.

## Licences and attribution

- **Code** (script, workflow, widget): MIT, see `LICENSE`.
- **Station data** in `data/`: Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). Source: Department for Transport, [NaPTAN and NPTG](https://beta-naptan.dft.gov.uk/).
- **Live departures** shown by the widget come from National Rail Enquiries through the Rail Data Marketplace, under that service's own terms; each user needs their own key.
