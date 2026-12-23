"""Which town a name means when several have it (``oracle.live.geo``): "Columbus" from
Indianapolis and from Atlanta, "Dublin" from Ohio, "Perth" from Glasgow.

The towns, how many people live in them and where they are come from GeoNames
(https://www.geonames.org, CC BY 4.0), which Open-Meteo's town search is made from. What a name
means to whom is a judgement: what somebody there would be surprised not to get.

The first part asks such questions from start to end. The second one holds each of the rules
behind the answers at its edge, with towns made up for it.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from oracle.live import geo
from oracle.live.geo import Geo, Place, haversine_km
from tests.fakes_live import FakeNet, fetcher, nominatim_row, offline, om_row, wiki_page, wikipedia

LANDS = {
    "AR": "Argentina", "AT": "Austria", "AU": "Australia", "BE": "Belgium", "BO": "Bolivia", "BR": "Brazil",
    "CA": "Canada", "CH": "Switzerland", "CO": "Colombia", "CU": "Cuba", "DE": "Germany", "EG": "Egypt", "ES": "Spain",
    "ET": "Ethiopia", "FR": "France", "GB": "United Kingdom", "IE": "Ireland", "IL": "Israel", "IN": "India",
    "IQ": "Iraq", "IT": "Italy", "JM": "Jamaica", "MA": "Morocco", "MX": "Mexico", "NI": "Nicaragua",
    "NZ": "New Zealand", "PH": "Philippines", "PK": "Pakistan", "SA": "Saudi Arabia", "SY": "Syria",
    "US": "United States", "VE": "Venezuela", "ZA": "South Africa",
}

# The towns that Open-Meteo finds for a name, the largest first: how many people, where, the
# country, the state or region, what it is when that is more than a town (PPLC: the capital of
# the country, PPLA: of the state) or less (PPLX: a part of a city), and what it is called when
# the name is only its short or its older form.
TOWNS: dict[str, list[tuple]] = {
    "Albany": [(101_228, 42.65, -73.76, "US", "New York", "PPLA"), (74_843, 31.58, -84.16, "US", "Georgia"),
               (52_175, 44.64, -123.11, "US", "Oregon"), (35_053, -35.03, 117.88, "AU", "Western Australia"),
               (19_735, 37.89, -122.30, "US", "California")],
    "Alexandria": [(5_263_542, 31.20, 29.92, "EG", "Alexandria"), (159_467, 38.80, -77.05, "US", "Virginia"),
                   (47_889, 31.31, -92.45, "US", "Louisiana"), (9_009, 38.96, -84.39, "US", "Kentucky")],
    "Amherst": [(122_366, 42.98, -78.80, "US", "New York"), (39_833, 42.37, -72.52, "US", "Massachusetts"),
                (12_135, 41.40, -82.22, "US", "Ohio"), (9_404, 45.83, -64.20, "CA", "Nova Scotia")],
    "Arlington": [(388_125, 32.74, -97.11, "US", "Texas"), (207_627, 38.88, -77.10, "US", "Virginia"),
                  (42_844, 42.42, -71.16, "US", "Massachusetts")],
    "Bath": [(101_557, 51.38, -2.36, "GB", "England"), (8_305, 43.91, -69.82, "US", "Maine"),
             (5_635, 42.34, -77.32, "US", "New York"), (2_667, 40.73, -75.39, "US", "Pennsylvania"),
             (2_083, 42.82, -84.45, "US", "Michigan")],
    "Berea": [(2_098_210, 36.20, 37.16, "SY", "Aleppo", "PPL", "Aleppo"), (18_874, 41.37, -81.85, "US", "Ohio"),
              (14_882, 37.57, -84.30, "US", "Kentucky"), (14_295, 34.89, -82.46, "US", "South Carolina")],
    "Berkeley": [(120_972, 37.87, -122.27, "US", "California"), (9_073, 38.75, -90.33, "US", "Missouri"),
                 (5_203, 41.89, -87.90, "US", "Illinois")],
    "Birmingham": [(1_157_603, 52.48, -1.90, "GB", "England"), (196_357, 33.52, -86.80, "US", "Alabama"),
                   (20_857, 42.55, -83.21, "US", "Michigan")],
    "Boston": [(653_833, 42.36, -71.06, "US", "Massachusetts", "PPLA"), (45_339, 52.98, -0.03, "GB", "England")],
    "Buffalo": [(258_071, 42.89, -78.88, "US", "New York"), (16_026, 45.17, -93.87, "US", "Minnesota")],
    "Burlington": [(186_948, 43.39, -79.84, "CA", "Ontario"), (52_472, 36.10, -79.44, "US", "North Carolina"),
                   (42_452, 44.48, -73.21, "US", "Vermont")],
    "Cambridge": [(145_674, 52.20, 0.12, "GB", "England"), (129_920, 43.36, -80.31, "CA", "Ontario"),
                  (110_402, 42.38, -71.11, "US", "Massachusetts"), (15_192, -37.88, 175.44, "NZ", "Waikato")],
    "Charleston": [(132_609, 32.78, -79.93, "US", "South Carolina"),
                   (46_838, 38.35, -81.63, "US", "West Virginia", "PPLA"),
                   (21_196, 39.50, -88.18, "US", "Illinois")],
    "Cleveland": [(365_379, 41.50, -81.70, "US", "Ohio"), (43_898, 35.16, -84.88, "US", "Tennessee")],
    "Columbia": [(142_416, 34.00, -81.03, "US", "South Carolina", "PPLA"),
                 (129_330, 38.95, -92.33, "US", "Missouri"), (99_615, 39.24, -76.84, "US", "Maryland"),
                 (10_191, 38.44, -90.20, "US", "Illinois")],
    "Columbus": [(913_175, 39.96, -83.00, "US", "Ohio", "PPLA"), (206_922, 32.46, -84.99, "US", "Georgia"),
                 (46_690, 39.20, -85.92, "US", "Indiana")],
    "Cordoba": [(2_106_734, -31.41, -64.19, "AR", "Cordoba", "PPL", "Córdoba"),
                (325_708, 37.89, -4.77, "ES", "Andalusia", "PPL", "Córdoba"),
                (204_721, 18.88, -96.93, "MX", "Veracruz", "PPL", "Córdoba")],
    "Corona": [(164_226, 33.88, -117.57, "US", "California"), (109_698, 40.75, -73.86, "US", "New York", "PPLX")],
    "Dartmouth": [(101_343, 44.67, -63.58, "CA", "Nova Scotia"), (5_610, 50.35, -3.58, "GB", "England")],
    "Dayton": [(135_512, 39.76, -84.19, "US", "Ohio"), (8_964, 39.24, -119.59, "US", "Nevada")],
    "Dorchester": [(97_826, 42.30, -71.07, "US", "Massachusetts", "PPLX"), (16_879, 50.72, -2.43, "GB", "England")],
    "Dublin": [(1_024_027, 53.33, -6.25, "IE", "Leinster", "PPLC"), (57_721, 37.70, -121.94, "US", "California"),
               (45_098, 40.10, -83.11, "US", "Ohio")],
    "Frankfurt": [(650_000, 50.12, 8.68, "DE", "Hesse", "PPL", "Frankfurt am Main"),
                  (57_107, 52.35, 14.55, "DE", "Brandenburg", "PPL", "Frankfurt (Oder)")],
    "Freshwater": [(8_584, -33.78, 151.29, "AU", "New South Wales"), (7_829, 50.68, -1.53, "GB", "England")],
    "Geneva": [(201_741, 46.20, 6.15, "CH", "Geneva"), (21_806, 41.89, -88.31, "US", "Illinois"),
               (13_062, 42.87, -76.98, "US", "New York"), (6_447, 39.66, -82.43, "US", "Ohio"),
               (6_051, 41.81, -80.95, "US", "Ohio"), (1_320, 40.59, -84.96, "US", "Indiana"),
               (1_316, 39.39, -85.72, "US", "Indiana")],
    "Granada": [(233_532, 37.19, -3.61, "ES", "Andalusia"), (89_409, 11.93, -85.95, "NI", "Granada"),
                (68_876, 3.55, -73.71, "CO", "Meta")],
    "Guadalajara": [(1_385_629, 20.68, -103.35, "MX", "Jalisco"),
                    (93_470, 40.63, -3.16, "ES", "Castille-La Mancha")],
    "Halle": [(237_865, 51.48, 11.98, "DE", "Saxony-Anhalt", "PPL", "Halle (Saale)"),
              (34_479, 50.73, 4.23, "BE", "Flanders"), (21_393, 52.06, 8.36, "DE", "North Rhine-Westphalia")],
    "Hamilton": [(569_353, 43.25, -79.85, "CA", "Ontario"), (192_100, -37.78, 175.28, "NZ", "Waikato"),
                 (62_407, 39.40, -84.56, "US", "Ohio"), (54_480, 55.77, -4.03, "GB", "Scotland"),
                 (6_772, 34.14, -87.99, "US", "Alabama"), (4_176, 42.83, -75.54, "US", "New York")],
    "Hastings": [(92_855, 50.86, 0.58, "GB", "England"), (88_300, -39.64, 176.85, "NZ", "Hawke's Bay")],
    "Hochdorf": [(8_192, 47.17, 8.29, "CH", "Lucerne"), (4_665, 48.69, 9.46, "DE", "Baden-Wurttemberg"),
                 (2_069, 48.03, 9.79, "DE", "Baden-Wurttemberg")],
    "Huntsville": [(215_006, 34.73, -86.59, "US", "Alabama"), (40_938, 30.72, -95.55, "US", "Texas"),
                   (19_816, 45.33, -79.22, "CA", "Ontario")],
    "Hyderabad": [(6_993_262, 17.38, 78.46, "IN", "Telangana"), (1_921_275, 25.40, 68.38, "PK", "Sindh")],
    "Kingston": [(937_700, 18.00, -76.79, "JM", "Kingston", "PPLC"), (132_485, 44.23, -76.48, "CA", "Ontario"),
                 (23_436, 41.93, -74.00, "US", "New York"), (12_941, 41.26, -75.90, "US", "Pennsylvania"),
                 (12_208, 41.99, -70.72, "US", "Massachusetts")],
    "London": [(8_961_989, 51.51, -0.13, "GB", "England", "PPLC"), (422_324, 42.98, -81.23, "CA", "Ontario")],
    "Lyons": [(520_774, 45.75, 4.85, "FR", "Auvergne-Rhône-Alpes", "PPL", "Lyon"),
              (10_722, 41.81, -87.82, "US", "Illinois"), (4_375, 32.20, -82.32, "US", "Georgia"),
              (3_619, 43.06, -76.99, "US", "New York")],
    "Medina": [(1_300_000, 24.47, 39.61, "SA", "Medina Region", "PPL", "Madinah"),
               (255_000, 30.96, 47.27, "IQ", "Basra", "PPL", "Al Madīnah"), (26_339, 41.14, -81.86, "US", "Ohio")],
    "Melbourne": [(5_435_590, -37.81, 144.96, "AU", "Victoria"), (84_678, 28.08, -80.61, "US", "Florida"),
                  (1_779, 36.06, -91.91, "US", "Arkansas")],
    "Nazareth": [(456_900, 8.55, 39.27, "ET", "Oromiya", "PPL", "Nazrēt"),
                 (77_445, 32.70, 35.30, "IL", "Northern District"), (5_681, 40.74, -75.31, "US", "Pennsylvania")],
    "Newark": [(281_944, 40.74, -74.17, "US", "New Jersey"), (47_986, 40.06, -82.40, "US", "Ohio")],
    "Newcastle": [(508_437, -32.93, 151.78, "AU", "New South Wales"),
                  (404_838, -27.76, 29.93, "ZA", "KwaZulu-Natal"),
                  (300_125, 54.97, -1.61, "GB", "England", "PPL", "Newcastle upon Tyne"),
                  (9_438, 35.25, -97.60, "US", "Oklahoma"), (7_444, 54.22, -5.89, "GB", "Northern Ireland"),
                  (3_534, 43.85, -104.20, "US", "Wyoming"), (2_659, 53.30, -6.50, "IE", "Leinster"),
                  (924, 53.07, -6.07, "IE", "Leinster")],
    "Newport": [(161_506, 51.59, -3.00, "GB", "Wales"), (24_884, 50.70, -1.29, "GB", "England"),
                (24_232, 41.49, -71.31, "US", "Rhode Island"), (15_354, 39.09, -84.50, "US", "Kentucky"),
                (12_741, 52.77, -2.38, "GB", "England"), (10_268, 44.64, -124.05, "US", "Oregon"),
                (4_769, 43.37, -72.17, "US", "New Hampshire"), (2_352, 51.98, 0.21, "GB", "England"),
                (1_580, 53.76, -0.70, "GB", "England"), (851, 52.02, -4.83, "GB", "Wales")],
    "Oakland": [(419_267, 37.80, -122.27, "US", "California"), (13_165, 41.01, -74.26, "US", "New Jersey")],
    "Oxford": [(162_100, 51.75, -1.26, "GB", "England"), (22_314, 34.37, -89.52, "US", "Mississippi"),
               (22_104, 39.51, -84.75, "US", "Ohio"), (8_742, 36.31, -78.59, "US", "North Carolina")],
    "Paris": [(2_138_551, 48.85, 2.35, "FR", "Île-de-France", "PPLC"), (24_782, 33.66, -95.56, "US", "Texas")],
    "Perth": [(2_384_371, -31.95, 115.86, "AU", "Western Australia"), (47_350, 56.40, -3.43, "GB", "Scotland")],
    "Peterborough": [(163_379, 52.57, -0.25, "GB", "England"), (85_807, 44.30, -78.32, "CA", "Ontario")],
    "Queenstown": [(118_599, -31.90, 26.88, "ZA", "Eastern Cape"), (10_442, -45.03, 168.66, "NZ", "Otago")],
    "Richmond": [(226_610, 37.55, -77.46, "US", "Virginia", "PPLA"),
                 (209_937, 49.17, -123.14, "CA", "British Columbia"), (109_708, 37.94, -122.35, "US", "California"),
                 (21_469, 51.46, -0.31, "GB", "England"), (8_413, 54.40, -1.73, "GB", "England")],
    "Rome": [(2_318_895, 41.89, 12.51, "IT", "Lazio", "PPLC"), (36_323, 34.26, -85.16, "US", "Georgia")],
    "Sale": [(972_299, 34.05, -6.80, "MA", "Rabat-Salé-Kénitra", "PPL", "Salé"),
             (62_550, 53.43, -2.32, "GB", "England")],
    "Salem": [(917_414, 11.65, 78.16, "IN", "Tamil Nadu"), (175_535, 44.94, -123.04, "US", "Oregon", "PPLA"),
              (42_869, 42.52, -70.90, "US", "Massachusetts"), (29_549, 42.79, -71.20, "US", "New Hampshire"),
              (25_432, 37.29, -80.05, "US", "Virginia")],
    "Santa Cruz": [(1_831_434, -17.79, -63.18, "BO", "Santa Cruz", "PPL", "Santa Cruz de la Sierra"),
                   (211_359, 28.47, -16.25, "ES", "Canary Islands", "PPL", "Santa Cruz de Tenerife"),
                   (133_230, -29.72, -52.43, "BR", "Rio Grande do Sul", "PPL", "Santa Cruz do Sul"),
                   (126_735, 14.60, 120.98, "PH", "Metro Manila"), (108_145, 14.28, 121.42, "PH", "Calabarzon"),
                   (66_647, 15.77, 119.91, "PH", "Central Luzon"), (64_220, 36.97, -122.03, "US", "California"),
                   (15_408, 14.91, 120.57, "PH", "Central Luzon")],
    "Valencia": [(1_619_470, 10.16, -68.00, "VE", "Carabobo"), (824_340, 39.47, -0.38, "ES", "Valencia"),
                 (148_456, 34.44, -118.61, "US", "California", "PPLX"),
                 (2_192, 34.80, -106.70, "US", "New Mexico")],
    "Verona": [(258_031, 45.44, 10.99, "IT", "Veneto"), (13_545, 40.83, -74.24, "US", "New Jersey"),
               (12_540, 42.99, -89.53, "US", "Wisconsin")],
    "Vienne": [(1_691_468, 48.21, 16.37, "AT", "Vienna", "PPLC", "Vienna"),
               (32_293, 45.53, 4.87, "FR", "Auvergne-Rhône-Alpes")],
    "Warren": [(134_056, 42.49, -83.01, "US", "Michigan"), (40_245, 41.24, -80.82, "US", "Ohio")],
    "Washington": [(689_545, 38.90, -77.04, "US", "District of Columbia", "PPLC"),
                   (67_085, 54.90, -1.52, "GB", "England"), (1_930, 50.90, -0.41, "GB", "England")],
    "Whitby": [(138_501, 43.88, -78.93, "CA", "Ontario"), (13_213, 54.49, -0.61, "GB", "England")],
    "Windsor": [(229_660, 42.30, -83.02, "CA", "Ontario"), (32_716, 40.48, -104.90, "US", "Colorado"),
                (31_560, 51.48, -0.60, "GB", "England"), (28_778, 41.85, -72.64, "US", "Connecticut")],
}
# Where the people are who ask: the town, its country, its state or region.
PEOPLE = {
    "Atlanta": (33.75, -84.39, "US", "Georgia"), "Auckland": (-36.85, 174.76, "NZ", "Auckland"),
    "Belfast": (54.60, -5.93, "GB", "Northern Ireland"), "Berlin": (52.52, 13.41, "DE", "Berlin"),
    "Boston": (42.36, -71.06, "US", "Massachusetts"), "Chicago": (41.85, -87.65, "US", "Illinois"),
    "Cincinnati": (39.13, -84.51, "US", "Ohio"), "Cleveland": (41.50, -81.70, "US", "Ohio"),
    "Columbus, Ohio": (39.96, -83.00, "US", "Ohio"), "Dallas": (32.78, -96.81, "US", "Texas"),
    "Delhi": (28.65, 77.23, "IN", "Delhi"), "Detroit": (42.33, -83.05, "US", "Michigan"),
    "Durban": (-29.86, 31.03, "ZA", "KwaZulu-Natal"), "Glasgow": (55.87, -4.26, "GB", "Scotland"),
    "Halifax": (44.64, -63.58, "CA", "Nova Scotia"), "Hamilton, Ontario": (43.25, -79.85, "CA", "Ontario"),
    "Indianapolis": (39.77, -86.16, "US", "Indiana"), "Karachi": (24.86, 67.01, "PK", "Sindh"),
    "London": (51.51, -0.13, "GB", "England"), "London, Ontario": (42.98, -81.23, "CA", "Ontario"),
    "Los Angeles": (34.05, -118.24, "US", "California"), "Lyon": (45.75, 4.85, "FR", "Auvergne-Rhône-Alpes"),
    "Madison": (43.07, -89.40, "US", "Wisconsin"), "Madrid": (40.42, -3.70, "ES", "Madrid"),
    "Manchester": (53.48, -2.24, "GB", "England"), "Miami": (25.77, -80.19, "US", "Florida"),
    "Minneapolis": (44.98, -93.26, "US", "Minnesota"), "Montreal": (45.51, -73.59, "CA", "Quebec"),
    "New York": (40.71, -74.01, "US", "New York"), "Newcastle": (54.97, -1.61, "GB", "England"),
    "Nottingham": (52.95, -1.15, "GB", "England"), "Orlando": (28.54, -81.38, "US", "Florida"),
    "Paris, Texas": (33.66, -95.56, "US", "Texas"), "Perth, Australia": (-31.95, 115.86, "AU", "Western Australia"),
    "Philadelphia": (39.95, -75.16, "US", "Pennsylvania"), "Plymouth": (50.37, -4.14, "GB", "England"),
    "Raleigh": (35.77, -78.64, "US", "North Carolina"), "San Francisco": (37.77, -122.42, "US", "California"),
    "Southampton": (50.90, -1.40, "GB", "England"), "St. Louis": (38.63, -90.20, "US", "Missouri"),
    "Sydney": (-33.87, 151.21, "AU", "New South Wales"), "Toronto": (43.71, -79.40, "CA", "Ontario"),
    "Washington": (38.90, -77.04, "US", "District of Columbia"),
}
SEVERAL, NOBODY = "several things", "nobody can be asked"  # (what Wikipedia says about the name; else which one it is about)
# Who asks, for which name, what Wikipedia's article of that name is about, which town is meant,
# and which others are named with it.
QUESTIONS = [
    ("Cincinnati", "Columbus", SEVERAL, "Ohio", ""),
    ("Indianapolis", "Columbus", SEVERAL, "Ohio", "Indiana"),
    ("Atlanta", "Columbus", SEVERAL, "Georgia", "Ohio"),
    ("San Francisco", "Dayton", SEVERAL, "Ohio", "Nevada"),
    ("Atlanta", "Cleveland", "Ohio", "Ohio", "Tennessee"),
    ("Chicago", "Charleston", SEVERAL, "South Carolina", "Illinois, West Virginia"),
    ("Minneapolis", "Buffalo", SEVERAL, "New York", "Minnesota"),
    ("New York", "Oakland", "California", "California", "New Jersey"),
    ("Chicago", "Berkeley", SEVERAL, "California", "Illinois"),
    ("Cleveland", "Warren", SEVERAL, "Ohio", "Michigan"),
    ("St. Louis", "Columbia", SEVERAL, "Missouri", "South Carolina"),
    ("Washington", "Columbia", SEVERAL, "Maryland", "South Carolina, Missouri"),
    ("Boston", "Salem", SEVERAL, "Massachusetts", "Oregon, India"),
    ("Boston", "Newark", SEVERAL, "New Jersey", ""),
    ("Washington", "Alexandria", "Egypt", "Virginia", "Egypt"),
    ("New York", "Alexandria", "Egypt", "Egypt", "Virginia"),
    ("Columbus, Ohio", "Hamilton", SEVERAL, "Ohio", "Ontario, New Zealand"),
    ("New York", "Hamilton", SEVERAL, "Ontario", "Ohio"),
    ("Columbus, Ohio", "Dublin", "Ireland", "Ohio", "California, Ireland"),
    ("Cincinnati", "Dublin", "Ireland", "Ireland", "Ohio"),
    ("Detroit", "Birmingham", "England", "Michigan", "Alabama, England"),
    ("Chicago", "Birmingham", "England", "England", "Alabama"),
    ("Orlando", "Melbourne", "Australia", "Florida", "Victoria"),
    ("Miami", "Melbourne", "Australia", "Victoria", "Florida"),
    ("Atlanta", "Rome", "Italy", "Italy", "Georgia"),
    ("Dallas", "Paris", "France", "France", "Texas"),
    ("Paris, Texas", "Paris", "France", "Texas", "France"),
    ("Raleigh", "Oxford", "England", "England", "North Carolina"),
    ("Cincinnati", "Oxford", "England", "Ohio", "England"),
    ("Philadelphia", "Verona", "Italy", "Italy", "New Jersey"),
    ("Madison", "Verona", "Italy", "Wisconsin", "Italy"),
    ("Indianapolis", "Geneva", "Switzerland", "Switzerland", "Illinois, Indiana"),
    ("Philadelphia", "Nazareth", "Israel", "Israel", "Pennsylvania"),
    ("Cleveland", "Medina", "Saudi Arabia", "Ohio", ""),
    ("Boston", "Lyons", SEVERAL, "France", ""),
    ("Los Angeles", "Albany", SEVERAL, "New York", "Oregon, Georgia"),
    ("New York", "Arlington", SEVERAL, "Virginia", "Texas"),
    ("Chicago", "Santa Cruz", SEVERAL, "California", "Philippines, Bolivia, Spain"),
    ("New York", "Newport", SEVERAL, "Rhode Island", "Wales, Kentucky, Oregon"),
    ("New York", "Kingston", SEVERAL, "Jamaica", "New York"),
    ("Chicago", "Newcastle", SEVERAL, "New South Wales", "England, South Africa"),
    ("Chicago", "Corona", SEVERAL, "California", "New York"),
    ("New York", "Corona", SEVERAL, "New York", "California"),
    ("Los Angeles", "Valencia", "Spain", "California", "Venezuela, Spain"),
    ("Chicago", "Valencia", "Spain", "Spain", "California"),
    ("Chicago", "Queenstown", "New Zealand", "New Zealand", ""),
    ("Cleveland", "Berea", NOBODY, "Ohio", "Syria, Kentucky, South Carolina"),
    ("Chicago", "Granada", SEVERAL, "Spain", ""),
    ("Chicago", "Bath", "England", "England", ""),
    ("Boston", "Bath", "England", "England", "Maine"),
    ("Glasgow", "Perth", "Australia", "Scotland", "Western Australia"),
    ("London", "Perth", "Australia", "Western Australia", "Scotland"),
    ("London", "Newport", SEVERAL, "Wales", ""),
    ("Southampton", "Newport", SEVERAL, "England", "Wales"),
    ("Manchester", "Whitby", "England", "England", "Ontario"),
    ("London", "Dorchester", SEVERAL, "England", "Massachusetts"),
    ("Manchester", "Sale", SEVERAL, "England", "Morocco"),
    ("London", "Boston", "Massachusetts", "Massachusetts", "England"),
    ("Nottingham", "Boston", "Massachusetts", "England", "Massachusetts"),
    ("London", "Washington", SEVERAL, "District of Columbia", "England"),
    ("Newcastle", "Washington", SEVERAL, "England", "District of Columbia"),
    ("Glasgow", "Richmond", SEVERAL, "England", "Virginia, British Columbia, California"),
    ("Glasgow", "Hamilton", SEVERAL, "Scotland", "Ontario, New Zealand, Ohio"),
    ("London", "Hamilton", SEVERAL, "Scotland", "Ontario"),
    ("London", "Windsor", SEVERAL, "England", "Ontario"),
    ("Belfast", "Newcastle", SEVERAL, "England", "New South Wales, Northern Ireland, South Africa"),
    ("London", "Freshwater", NOBODY, "England", ""),
    ("Plymouth", "Dartmouth", SEVERAL, "England", "Nova Scotia"),
    ("London, Ontario", "London", "England", "Ontario", "England"),
    ("Toronto", "London", "England", "England", "Ontario"),
    ("Hamilton, Ontario", "Huntsville", SEVERAL, "Ontario", "Alabama"),
    ("Toronto", "Huntsville", SEVERAL, "Ontario", "Alabama"),
    ("Halifax", "Amherst", SEVERAL, "Nova Scotia", "New York"),
    ("Toronto", "Peterborough", "England", "Ontario", "England"),
    ("Montreal", "Burlington", SEVERAL, "Ontario", "Vermont"),
    ("Sydney", "Newcastle", SEVERAL, "New South Wales", ""),
    ("Perth, Australia", "Albany", SEVERAL, "Western Australia", "New York, Georgia, Oregon"),
    ("Auckland", "Hastings", "England", "New Zealand", "England"),
    ("Auckland", "Cambridge", "England", "New Zealand", "Ontario, England, Massachusetts"),
    ("Auckland", "Hamilton", SEVERAL, "New Zealand", "Ontario"),
    ("Auckland", "Queenstown", SEVERAL, "New Zealand", "South Africa"),
    ("Karachi", "Hyderabad", "India", "Pakistan", "India"),
    ("Delhi", "Hyderabad", "India", "India", ""),
    ("Durban", "Newcastle", SEVERAL, "South Africa", "New South Wales"),
    ("Berlin", "Frankfurt", "Hesse", "Hesse", "Brandenburg"),
    ("Berlin", "Halle", SEVERAL, "Saxony-Anhalt", ""),
    ("Berlin", "Hochdorf", SEVERAL, "Baden-Wurttemberg", ""),
    ("Lyon", "Vienne", SEVERAL, "France", "Austria"),
    ("Madrid", "Cordoba", SEVERAL, "Spain", "Argentina"),
    ("Madrid", "Guadalajara", "Mexico", "Spain", "Mexico"),
]


def towns(name: str, listed: list[tuple] | None = None) -> list[dict[str, Any]]:
    """The towns of a name as Open-Meteo lists them."""
    found = []
    for people, lat, lon, land, state, *more in listed or TOWNS[name]:
        sort, called = more[0] if more else "PPL", more[1] if len(more) > 1 else name
        found.append(om_row(called, lat, lon, country_code=land, country=LANDS[land], admin1=state, population=people,
                            feature_code=sort))
    return found


def somebody(who: str) -> Place:
    lat, lon, land, state = PEOPLE[who]
    return Place(name=who.split(",")[0], lat=lat, lon=lon, region=state, country=LANDS[land], country_code=land)


def said_where(label: str) -> str:
    """The part of a label that tells one town of a name from another: "Ohio", "England", "Egypt"."""
    parts = label.split(", ")
    by_state = parts[-1] in ("United States", "Canada", "Australia", "United Kingdom", "Germany") and len(parts) > 2
    return parts[-2] if by_state else parts[-1]


async def ask(name: str, rows: list[dict[str, Any]], *, wiki: Any = offline, on_map: Any = offline,
              near: Place | None = None, country: str = "") -> tuple[Place, FakeNet]:
    """What a name leads to when Open-Meteo has these rows for it, and who was asked."""
    web = (FakeNet().on(geo.OPEN_METEO_GEOCODE, {"results": rows}, name=name)
           .on(geo.WIKIPEDIA_API, wiki).on(geo.NOMINATIM_SEARCH, on_map))
    return await Geo(fetcher(web)).geocode(name, near=near, country=country), web


def article(name: str, about: str) -> Any:
    """Wikipedia, with an article of this name about one of its towns, or about several things."""
    if about == NOBODY:
        return offline
    if about == SEVERAL:
        return wikipedia(wiki_page(name, several=True))
    town = next(row for row in towns(name) if about in (row["admin1"], row["country"]))
    return wikipedia(wiki_page(name, town["latitude"], town["longitude"], about="City", sort="city"))


@pytest.mark.parametrize(("who", "name", "about", "meant", "others"), QUESTIONS,
                         ids=[f"{name} from {who}" for who, name, *_rest in QUESTIONS])
async def test_the_town_somebody_means_and_the_others_it_is_named_with(who: str, name: str, about: str, meant: str,
                                                                       others: str) -> None:
    place, _web = await ask(name, towns(name), wiki=article(name, about), near=somebody(who))
    assert said_where(place.label()) == meant
    assert ", ".join(map(said_where, place.others)) == others


# Two letters behind a name can stand for an American state and for a country. (Of every town the
# first one is what Open-Meteo puts first.)
LETTERS: dict[str, list[tuple]] = {
    "Richmond": TOWNS["Richmond"], "Salem": [*TOWNS["Salem"], (6_217, 38.61, -86.10, "US", "Indiana")],
    "London": [*TOWNS["London"], (1_869, 36.48, -119.44, "US", "California")],
    "Trinidad": [(60_206, 21.80, -79.98, "CU", "Sancti Spíritus"), (11_734, 5.41, -71.66, "CO", "Casanare"),
                 (8_153, 37.17, -104.50, "US", "Colorado")],
    "Ontario": [(171_214, 34.06, -117.65, "US", "California"), (10_999, 44.03, -116.96, "US", "Oregon")],
    "Toronto": [(2_731_571, 43.71, -79.40, "CA", "Ontario", "PPLA")],
    "Quebec": [(531_902, 46.81, -71.21, "CA", "Quebec", "PPLA", "Québec")],
    "Alberta": [(0, 55.0, -115.0, "CA", "Alberta", "ADM1")], "Calgary": [(1_306_784, 51.05, -114.09, "CA", "Alberta")],
    "Florida": [(2_888, 41.33, -74.36, "US", "New York")], "Jacksonville": [(949_611, 30.33, -81.66, "US", "Florida")],
}


@pytest.mark.parametrize(("who", "words", "meant"), [
    ("New York", "Richmond, CA", "Richmond, California"), ("London", "Richmond, CA", "Richmond, California"),
    ("", "Richmond, CA", "Richmond, California"), ("New York", "Richmond CA", "Richmond, California"),
    ("New York", "Richmond, CA, USA", "Richmond, California"), ("New York", "richmond, ca", "Richmond, California"),
    ("New York", "Trinidad, CO", "Trinidad, Colorado"),
    # In the country itself its letters are its own, and so is its name everywhere.
    ("Toronto", "Richmond, CA", "Richmond, British Columbia"), ("New York", "Richmond, Canada", "Richmond, British Columbia"),
    ("New York", "Richmond, BC", "Richmond, British Columbia"), ("Delhi", "Salem, IN", "Salem, Tamil Nadu"),
    # Only Americans mean the small one beside a town a hundred times as large.
    ("New York", "Salem, IN", "Salem, Indiana"), ("London", "Salem, IN", "Salem, Tamil Nadu"),
    ("", "Salem, IN", "Salem, Tamil Nadu"), ("New York", "London, CA", "London, California"),
    ("Manchester", "London, CA", "London, Ontario"), ("New York", "London, Ontario, CA", "London, Ontario"),
    # A province that is a town as well.
    ("New York", "Ontario, CA", "Ontario, California"), ("London", "Ontario, CA", "Ontario, California"),
    ("", "Ontario, CA", "Ontario, California"), ("New York", "Ontario CA", "Ontario, California"),
    ("Toronto", "Ontario, CA", "Toronto, Ontario"), ("New York", "Ontario, Canada", "Toronto, Ontario"),
    ("New York", "Ontario, OR", "Ontario, Oregon"), ("New York", "Alberta, CA", "Calgary, Alberta"),
    ("New York", "Quebec, CA", "Québec, Quebec"), ("New York", "Florida, USA", "Jacksonville, Florida"),
])
async def test_two_letters_behind_a_name_are_an_american_state_before_a_country(who: str, words: str, meant: str) -> None:
    near = somebody(who) if who else None
    assert await letters_mean(words, near=near, country=near.country_code if near is not None else "") == meant


@pytest.mark.parametrize(("country", "words", "meant"), [
    ("US", "Salem, IN", "Salem, Indiana"), ("US", "Salem IN", "Salem, Indiana"), ("IN", "Salem, IN", "Salem, Tamil Nadu"),
    ("US", "London, CA", "London, California"), ("CA", "Richmond, CA", "Richmond, British Columbia"),
    ("CA", "Ontario, CA", "Toronto, Ontario"),
])
async def test_the_country_is_enough_to_say_what_two_letters_stand_for(country: str, words: str, meant: str) -> None:
    """When nobody knows where the user is: the town that somebody types as their own is looked up so."""
    assert await letters_mean(words, near=None, country=country) == meant


@pytest.mark.parametrize(("country", "meant"), [("US", "Indiana"), ("IN", "Tamil Nadu")])
async def test_the_country_counts_as_well_when_the_whole_words_are_found(country: str, meant: str) -> None:
    assert await letters_mean("Salem, IN", near=None, country=country, whole=True) == f"Salem, {meant}"


async def letters_mean(words: str, *, near: Place | None, country: str, whole: bool = False) -> str:
    """The town and the state of ``LETTERS`` that some words lead to, when only Open-Meteo answers:
    when it is asked for the name alone, or (``whole``) for all the words at once."""
    web = FakeNet().on(geo.WIKIPEDIA_API, offline).on(geo.NOMINATIM_SEARCH, offline).on(geo.OPEN_METEO_GEOCODE, {})
    for name, listed in LETTERS.items():
        for written in [words] if whole and words.startswith(name) else [name, name.lower()]:
            web.on(geo.OPEN_METEO_GEOCODE, {"results": towns(name, listed)}, name=written)
    place = await Geo(fetcher(web)).geocode(words, near=near, country=country)
    return f"{place.name}, {place.region}"


# ---------------------------------------------------------------------------
# The rules, each at its edge
# ---------------------------------------------------------------------------

HERE = Place(name="Here", lat=0.0, lon=0.0, region="Ohio", country="United States", country_code="US")
DEGREE = haversine_km(0.0, 0.0, 0.0, 1.0)  # (kilometres)


def town(people: int, km: float = 5_000, land: str = "US", *, state: str = "", sort: str = "PPL",
         name: str = "Springfield") -> dict[str, Any]:
    """A town that many kilometres east of HERE (west of it below 0)."""
    return om_row(name, 0.0, km / DEGREE, country_code=land, country=LANDS[land], admin1=state, population=people,
                  feature_code=sort)


def test_the_larger_a_town_the_further_off_it_is_meant_before_a_larger_one() -> None:
    for people, km in ((200, 101), (10_000, 150), (39_000, 295), (40_000, 300), (5_000_000, 300)):
        assert geo._reach(town(people)) == pytest.approx(km)
    assert geo._reach(town(5_000_000, sort="PPLX")) == 100  # a part of a city: in and around that city


def test_a_town_draws_people_by_its_size_and_its_distance() -> None:
    assert geo._pull(town(100_000, 100), HERE) == pytest.approx(1_000)
    assert geo._pull(town(100_000, 400), HERE) == pytest.approx(250)
    # Nearer than 50 km makes no difference, and one whose people nobody has counted draws next to nobody.
    assert geo._pull(town(100_000, 2), HERE) == geo._pull(town(100_000, 49), HERE) == pytest.approx(2_000)
    assert geo._pull(town(0, 100), HERE) == pytest.approx(0.01)


def test_a_town_in_the_users_own_state_draws_them_twice_as_strongly() -> None:
    assert geo._pull(town(100_000, 100, state="Ohio"), HERE) == pytest.approx(2_000)
    assert geo._pull(town(100_000, 100, state="Iowa"), HERE) == pytest.approx(1_000)
    assert geo._pull(town(100_000, 100, state="Ohio"), replace(HERE, region="OH")) == pytest.approx(2_000)
    # Not by a state of the same name elsewhere, and England is no state in that way.
    assert geo._pull(town(100_000, 100, "CA", state="Ohio"), HERE) == pytest.approx(1_000)
    london = replace(HERE, region="England", country_code="GB")
    assert geo._pull(town(100_000, 100, "GB", state="England"), london) == pytest.approx(1_000)
    # Nobody's state is not a state.
    assert geo._pull(town(100_000, 100), replace(HERE, region="")) == pytest.approx(1_000)


def test_a_town_in_the_users_own_country_draws_them_twice_as_strongly_beside_one_abroad() -> None:
    assert geo._pull(town(100_000, 100), HERE, land=True) == pytest.approx(2_000)
    assert geo._pull(town(100_000, 100, state="Ohio"), HERE, land=True) == pytest.approx(4_000)
    assert geo._pull(town(100_000, 100, "CA"), HERE, land=True) == pytest.approx(1_000)
    assert geo._draws_more(town(100_000, 199), town(100_000, 100, "CA"), HERE)
    assert not geo._draws_more(town(100_000, 201), town(100_000, 100, "CA"), HERE)
    assert not geo._draws_more(town(100_000, 199), town(100_000, 100), HERE)


@pytest.mark.parametrize(("row", "other", "outdraws"), [
    # About as large, or not twenty times as large, in the same country: the stronger draw.
    (town(30_000, 100), town(200_000, 900), True), (town(30_000, 100), town(200_000, 600), False),
    # Far larger: seven times the draw.
    (town(49_999, 100), town(1_000_000, 14_100), True), (town(49_999, 100), town(1_000_000, 13_900), False),
    # One at home beside one abroad: the stronger draw, and home counts twice.
    (town(30_000, 100), town(500_000, 900, "IT"), True), (town(30_000, 100), town(500_000, 800, "IT"), False),
    # Beside a capital: seven times the draw.
    (town(30_000, 100), town(500_000, 6_000, "IT", sort="PPLC"), True),
    (town(30_000, 100), town(500_000, 5_800, "IT", sort="PPLC"), False),
    # One across the border beside one at home: seven times the draw.
    (town(200_000, 100, "CA"), town(100_000, 1_000), True), (town(200_000, 100, "CA"), town(100_000, 500), False),
    # A small town some way off never hides a sizeable one of the same country ...
    (town(19_999, 60), town(50_000, 5_000), False), (town(19_999, 60), town(49_999, 5_000), True),
    (town(20_000, 60), town(50_000, 5_000), True), (town(9_999, 49), town(50_000, 5_000), True),
    # ... but it can be meant before one abroad, unless that is twenty times as large.
    (town(19_999, 60), town(50_000, 5_000, "IT"), True), (town(19_999, 60), town(399_980, 15_000, "IT"), True),
    (town(19_999, 60), town(400_000, 15_000, "IT"), False), (town(20_000, 60), town(400_001, 15_000, "IT"), True),
    # In the user's own area half that size will do.
    (town(9_999, 40), town(300_000, 15_000), False), (town(10_000, 40), town(300_000, 10_600), True),
    (town(10_000, 40), town(300_000, 10_400), False),
])
def test_a_near_town_is_meant_when_it_draws_people_more_strongly(row: dict, other: dict, outdraws: bool) -> None:
    assert geo._outdraws(row, other, HERE) is outdraws


def test_two_letters_can_mean_the_country_when_its_town_is_over_a_hundred_times_as_large() -> None:
    there, abroad = town(10_000, state="Indiana"), town(1_000_000, land="IN", state="Tamil Nadu")
    giant = {**abroad, "population": 1_000_001}
    for home in ("", "GB"):
        assert geo._in_the_state([abroad, there], ["IN"], home) == [there]
        assert geo._in_the_state([giant, there], ["IN"], home) == [giant, there]
        # (The largest one of the state is what counts.)
        larger = [town(5, state="Indiana"), town(10_001, state="Indiana")]
        assert geo._in_the_state([giant, *larger], ["IN"], home) == larger
    assert geo._in_the_state([giant, there], ["in"], "US") == [there]
    assert geo._in_the_state([abroad, there], ["in"], "") == [there]
    # Other words, a name that only the country has, and the country itself leave them as they are.
    for words, home in ((["India"], "US"), ([], "US"), (["IN"], "IN")):
        assert geo._in_the_state([abroad, there], words, home) == [abroad, there]
    for home in ("US", "GB"):
        assert geo._in_the_state([abroad], ["IN"], home) == [abroad]


def test_two_letters_that_are_a_state_in_two_countries() -> None:
    """WA is Washington to Americans. To others it is that or Western Australia, whichever is nearer or larger."""
    american, australian = town(2_500, state="Washington"), town(14_000, land="AU", state="Western Australia")
    assert geo._in_the_state([australian, american], ["WA"], "US") == [american]
    for home in ("AU", "GB", ""):
        assert geo._in_the_state([australian, american], ["WA"], home) == [australian, american]


def test_a_town_abroad_has_no_lead_when_the_name_is_known_to_stand_for_none() -> None:
    border, italy = town(30_000, 100, "CA"), town(500_000, 2_000, "IT")
    assert geo._outdraws(border, italy, HERE, known=False) and not geo._outdraws(border, italy, HERE)
    # (One in the same country keeps it: that lead is not the name's.)
    near, far = town(49_999, 100), town(1_000_000, 3_000)
    assert not geo._outdraws(near, far, HERE, known=False)


@pytest.mark.parametrize(("row", "picked", "close"), [
    # Within 300 km, and a village at least.
    (town(100_000, 299), town(100_000, 9_000), True), (town(100_000, 301), town(100_000, 9_000), False),
    (town(1_000, 10), town(1_000), True), (town(999, 10), town(1_000), False),
    # A town of some size has to draw them a third as strongly as the one that is meant.
    (town(20_000, 100), town(1_000_000, 1_700), True), (town(20_000, 100), town(1_000_000, 1_600), False),
    # So does one that is not much smaller than that, and any in their own area.
    (town(19_999, 100), town(399_980, 700), True), (town(19_999, 100), town(399_980, 600), False),
    (town(5_000, 49), town(1_000_000, 3_400), True), (town(5_000, 49), town(1_000_000, 3_300), False),
    # Any other one as strongly.
    (town(19_999, 100), town(1_000_000, 4_900), False), (town(19_999, 100), town(1_000_000, 5_100), True),
    (town(5_000, 51), town(1_000_000, 3_400), False), (town(5_000, 51), town(1_000_000, 10_300), True),
])
def test_a_town_near_the_user_is_worth_a_word_beside_a_far_one(row: dict, picked: dict, close: bool) -> None:
    assert geo._close_by(row, picked, HERE) is close
    assert not geo._close_by(row, picked, None)


@pytest.mark.parametrize(("picked", "rival", "doubtful"), [
    # Seven times the draw is beyond doubt for a town of 36,000 people ...
    (town(36_000, 100), town(500_000, 5_000, "GB"), False), (town(36_000, 100), town(500_000, 4_800, "GB"), True),
    # ... and one half that size needs twice as much.
    (town(18_000, 100), town(500_000, 10_000, "GB"), True), (town(18_000, 100), town(500_000, 19_600, "GB"), False),
    # Not in the user's own area, not for a small town abroad, and not for one in the same country.
    (town(5_000, 49), town(500_000, 5_000, "GB"), False), (town(5_000, 51), town(500_000, 5_000, "GB"), True),
    (town(5_000, 100), town(49_999, 5_000, "GB"), False), (town(5_000, 100), town(50_000, 5_000, "GB"), True),
    (town(5_000, 100), town(500_000, 5_000), False),
])
def test_a_small_town_some_way_off_is_doubted_for_a_sizeable_one_abroad(picked: dict, rival: dict,
                                                                         doubtful: bool) -> None:
    assert geo._doubtful(picked, [rival], HERE) is doubtful
    assert geo._doubtful(picked, [town(100, 9_000, "GB"), rival], HERE) is doubtful
    assert not geo._doubtful(picked, [], HERE)


def test_of_several_towns_at_home_one_much_nearer_for_its_size_is_meant() -> None:
    first = town(100_000, 1_000)
    for near, much in ((town(100_000, 495), True), (town(100_000, 505), False)):
        assert geo._nearer([first, near], HERE) is (near if much else first)
    # Beside the capital of a state, or one far larger, it has to be nearer still.
    for sort, near, much in (("PPLA", town(100_000, 145), False), ("PPLA", town(100_000, 140), True),
                             ("PPLA2", town(100_000, 145), True)):
        seat = town(100_000, 1_000, sort=sort)
        assert geo._nearer([seat, near], HERE) is (near if much else seat)
    huge = town(100_000, 10_000)
    assert geo._nearer([huge, near := town(5_000, 100)], HERE) is near
    assert geo._nearer([huge, town(4_999, 100)], HERE) is huge
    assert geo._nearer([huge, near := town(4_999, 70)], HERE) is near
    # Beside one in another country it only has to draw them more (and home counts twice).
    assert geo._nearer([first, near := town(100_000, 499, "CA")], HERE) is near
    assert geo._nearer([first, town(100_000, 501, "CA")], HERE) is first
    # Of several nearer ones the one that draws them most; and nobody knows what is near without the user's place.
    assert geo._nearer([first, town(100_000, 600), near := town(100_000, 500)], HERE) is near
    assert geo._nearer([first, town(100_000, 500)], None) is first


def test_the_seat_of_a_state_counts_twice_where_it_is_asked_who_would_think_of_it() -> None:
    assert geo._weight(town(100_000, sort="PPLA")) == 200_000
    for sort in ("PPL", "PPLA2", "PPLC", "PPLX"):
        assert geo._weight(town(100_000, sort=sort)) == 100_000
    assert geo._weight({}) == 0


def test_the_other_towns_that_are_worth_naming() -> None:
    def named(row: dict, meant: dict, near: Place | None = None) -> bool:
        assert geo._worth_naming([meant], meant, "US", near) == []
        return geo._worth_naming([meant, row], meant, "US", near) == [row]

    # Beside one at home those of 20,000 people, or of four tenths of its size.
    assert named(town(20_000), town(100_000)) and not named(town(19_999), town(100_000))
    assert named(town(4_000), town(10_000)) and not named(town(3_999), town(10_000))
    # Beside one abroad a twentieth of its size will do ("Newcastle" is not Wyoming's).
    assert named(town(15_000), town(300_000, 1, "AU")) and not named(town(14_999), town(300_000, 1, "AU"))
    assert named(town(20_000), town(1_000_000, 1, "AU"))
    # One abroad however small, and one near the user or in their own area.
    assert named(town(100, 1, "GB"), town(100_000))
    assert named(town(8_000, 100), town(100_000, 5_000), HERE) and not named(town(8_000, 100), town(100_000, 5_000))
    assert named(town(1_000, 49), town(100_000, 200), HERE) and not named(town(1_000, 51), town(100_000, 200), HERE)


def test_the_towns_that_share_a_name_with_another() -> None:
    picked = town(200_000, 0)
    others = [town(10_000, 100), town(9_999, 200), town(50_000, 300, sort="PPLX"), town(50_000, 400, sort="ADM2"),
              town(50_000, 500, name="Springfield Hill"), town(50_000, 49), town(50_000, 51, "CA"),
              {**town(50_000, 600), "latitude": None}]
    assert geo._namesakes(picked, [picked, *others], "springfield") == [others[0], others[6]]
    assert geo._namesakes({**picked, "latitude": None}, [picked, *others], "springfield") == []


def test_a_town_at_home_that_is_about_as_large_is_meant_before_the_one_the_name_stands_for() -> None:
    italy = town(100_000, 1, "IT")

    def stands(*home: dict, near: Place | None = None, country: str = "US") -> tuple[str, float, list[str]]:
        place = geo._stands_for(italy, [italy, *home], country, near)
        assert place is not None
        return place.country_code, round(place.lon * DEGREE), [said.split(", ")[-1] for said in place.others]

    assert stands(town(85_000, 3_000)) == ("US", 3_000, ["Italy"])
    assert stands(town(85_000, 3_000), town(90_000, 4_000), town(89_000, 5_000)) == ("US", 4_000, ["Italy"])
    # A somewhat smaller one is named, and so is one near the user; the others are not.
    assert stands(town(84_999, 3_000)) == stands(town(40_000, 3_000)) == ("IT", 1, ["United States"])
    assert stands(town(39_999, 3_000)) == ("IT", 1, [])
    # The capital of a state is thought of like a town twice its size; but it does not go first for that.
    assert stands(town(20_000, 3_000, sort="PPLA")) == ("IT", 1, ["United States"])
    assert stands(town(19_999, 3_000, sort="PPLA")) == ("IT", 1, [])
    assert stands(town(84_999, 3_000, sort="PPLA"))[0] == "IT"
    assert stands(town(84_999, 3_000), country="DE") == stands(town(85_000, 3_000), country="") == ("IT", 1, [])
    far = town(100_000, 9_000, "IT")
    place = geo._stands_for(far, [far, town(5_000, 60), town(30_000, 4_000)], "US", HERE)
    assert place is not None and (place.country_code, place.others) == ("IT", ("Springfield, United States",))


def test_a_town_on_the_border_is_its_half_on_the_users_own_side() -> None:
    picked = town(88_000, 1, "CA")
    half = town(1_000, 10.9)
    assert geo._own_side(picked, [picked, half], "US") is half
    assert geo._own_side(picked, [picked, half], "CA") is picked and geo._own_side(picked, [picked, half], "") is picked
    assert geo._own_side(half, [town(2_000, 5), half], "US") is half and geo._own_side(None, [half], "US") is None
    for other in (town(1_000, 11.1), town(999, 10.9), town(1_000, 10.9, sort="PRK"), town(1_000, 10.9, "MX"),
                  town(1_000, 10.9, name="Springfield Heights")):
        assert geo._own_side(picked, [picked, other], "US") is picked


# ---------------------------------------------------------------------------
# Which of them leads, and which others count
# ---------------------------------------------------------------------------


def test_people_mean_the_town_they_are_in_by_its_name() -> None:
    large, hamlet = town(1_000_000, 5_000, "IT"), town(500, 29)
    springfield = replace(HERE, name="Springfield")
    assert geo._drawn([large, hamlet], springfield) is hamlet and geo._drawn([large, hamlet], HERE) is large
    assert geo._drawn([large, town(500, 31)], springfield) is large


def test_of_several_near_towns_the_one_that_draws_people_most_is_meant() -> None:
    larger, nearer = town(50_000, 40, state="Iowa"), town(20_000, 10, state="Iowa")
    assert geo._drawn([larger, nearer], HERE) is larger
    assert geo._drawn([larger, own := town(26_000, 40, state="Ohio")], HERE) is own
    # Nobody lives there, or nobody has counted them: the nearer one ("Madison Square" is a park in
    # Savannah and one in Baltimore). It does not go before a village.
    far, park = town(0, 1_150, sort="PRK"), town(0, 299, sort="PRK")
    assert geo._drawn([far, park], HERE) is park and geo._drawn([far, town(0, 301, sort="PRK")], HERE) is far
    assert geo._drawn([village := town(21, 1_150), park], HERE) is village
    assert geo._drawn([town(0, 40), near := town(0, 10)], HERE) is near
    # It has to draw them more than every other one, and not only more than the largest.
    large, some, more = town(500_000, 10_000, "IT"), town(30_000, 100), town(200_000, 400)
    assert geo._drawn([large, some], HERE) is some and geo._drawn([large, more, some], HERE) is large


def rivals(picked: dict, *rows: dict, near: Place | None = None) -> list[dict]:
    return geo._rivals(picked, [picked, *rows], "springfield", "US", near)


def test_the_towns_that_can_be_meant_beside_a_small_one() -> None:
    """Beside a small place far away only one at home counts."""
    france, home = town(12_000, 7_000, "FR"), town(1_000, 3_000)
    for km, people, near, found in ((5_000, 9_999, HERE, [home]), (5_000, 10_000, HERE, [home, france]),
                                    (299, 9_999, HERE, [home, france]), (301, 9_999, HERE, [home]),
                                    (299, 9_999, None, [home])):
        assert rivals(town(people, km, "IT"), france, home, near=near) == found
    assert rivals(town(9_999, 5_000), france, town(12_000, 7_000), near=HERE) == []


def test_the_towns_near_the_user_and_at_home_come_first_and_of_those_the_strongest_draw() -> None:
    picked = town(300_000, 9_000, "IT")
    close, home, further = town(100_000, 100, "CA"), town(150_000, 4_000), town(200_000, 6_000)
    france, spain = town(150_000, 8_000, "FR"), town(160_000, 9_500, "ES")
    rows = (spain, further, france, home, close)
    assert rivals(picked, *rows, near=HERE) == [close, home, further, france, spain]
    # Nobody knows where the user is: those at home as Open-Meteo lists them, the others by their size.
    assert rivals(picked, *rows) == [further, home, spain, france]


def test_a_state_capital_can_be_meant_beside_a_town_twice_as_large_for_it() -> None:
    """Toledo in Spain, 87,000 people, beside the one in Ohio, and before the one in Brazil."""
    ohio = town(270_000, 5_000)
    spain, brazil = town(87_000, 6_000, "ES", sort="PPLA"), town(132_000, 9_000, "BR")
    assert rivals(ohio, spain, brazil) == rivals(ohio, brazil, spain) == [spain, brazil]
    assert rivals(ohio, brazil, spain, near=HERE) == [spain, brazil]
    assert rivals(ohio, {**spain, "feature_code": "PPL"}, brazil) == [brazil]
    # (Forty for every hundred of the first one's people, counted twice.)
    assert rivals(ohio, seat := town(54_000, 6_000, "ES", sort="PPLA")) == [seat]
    assert rivals(ohio, town(53_999, 6_000, "ES", sort="PPLA")) == []
    # One that nobody has counted the people of does no harm.
    assert rivals(ohio, {**spain, "population": None}, brazil, near=HERE) == [brazil]


def first(picked: dict, *others: dict, heard: bool = True, near: Place | None = None) -> dict:
    """The town of a name that is meant when it stands for none by itself, for somebody in the
    United States."""
    rows = [picked, *others]
    return geo._at_home_first(picked, rivals(picked, *others, near=near), rows, "springfield", "US", near, heard=heard)


def test_one_at_home_goes_before_one_abroad_that_is_not_seven_times_as_large() -> None:
    italy = town(200_000, 9_000, "IT")
    assert first(italy, home := town(28_572)) is home and first(italy, town(28_571)) is italy
    # A big town at home always does, unless the other is a great capital.
    huge = town(5_000_000, 9_000, "IT")
    assert first(huge, home := town(100_000)) is home and first(huge, town(99_999)) is huge
    capital = town(5_000_000, 9_000, "IT", sort="PPLC")
    assert first(capital, town(100_000)) is capital and first(capital, home := town(715_000)) is home
    # Beside a town that only had the name once, one of some size does.
    harare = town(1_500_000, 9_000, "IT", name="Harare")
    assert first(harare, home := town(20_000)) is home and first(harare, town(19_999)) is harare


def test_one_at_home_goes_first_unasked_only_beside_a_small_one_or_another_name() -> None:
    """Wikipedia cannot be asked: the name may well stand for the one abroad."""
    assert first(town(10_000, 1, "IT"), town(9_000), heard=False)["country_code"] == "IT"
    assert first(town(9_999, 1, "IT"), town(9_000), heard=False)["country_code"] == "US"
    assert first(town(1_500_000, 1, "IT", name="Harare"), town(20_000), heard=False)["country_code"] == "US"
    # At home, nothing is doubted then.
    listed, nearer = town(9_000, 280), town(20_000, 100)
    assert first(listed, nearer, near=HERE) is nearer and first(listed, nearer, near=HERE, heard=False) is listed


def test_a_smaller_town_at_home_goes_first_when_it_draws_people_more_than_the_others() -> None:
    italy = town(100_000, 10_000, "IT")
    assert first(italy, home := town(10_000, 1_900), near=HERE) is home and first(italy, town(10_000, 1_900)) is italy
    assert first(italy, town(10_000, 2_100), near=HERE) is italy
    # A small one only as far as people can mean it before a larger one.
    assert first(italy, home := town(9_999, 149), near=HERE) is home and first(italy, town(9_999, 151), near=HERE) is italy
    # It has to draw them more than the one across the border, too.
    assert first(italy, home := town(12_000, 200), near=HERE) is home
    assert first(italy, town(12_000, 200), town(90_000, 250, "CA"), near=HERE) is italy
    # A part of a city at home counts in and around that city.
    large = town(300_000, 9_000, "IT")
    assert first(large, part := town(50_000, 99, sort="PPLX"), near=HERE) is part
    assert first(large, town(50_000, 101, sort="PPLX"), near=HERE) is large


def test_an_article_is_about_a_part_of_a_city_only_when_it_is_about_no_town() -> None:
    page = geo._Article(title="Springfield", lat=0.0, lon=0.0, km=30.0)
    part, whole = town(5_000, 1, sort="PPLX"), town(9_000, 10)
    assert geo._about(page, [part, whole]) is whole and geo._about(page, [part, town(9_000, 31)]) is part
    assert geo._about(page, [town(9_000, 12), near := town(100, 5)]) is near
    assert geo._about(page, [town(9_000, 1, sort="PRK")]) is None and geo._about(None, [whole]) is None
    # What was picked counts, whatever it is.
    island = town(9_000, 1, sort="ISL")
    assert geo._about(page, [island, whole]) is whole and geo._about(page, [island, whole], island) is island


def test_which_town_of_the_list_an_entry_of_the_map_is() -> None:
    spot = Place(name="Springfield", lat=0.0, lon=0.0, kind="city")
    near, far = town(100, 29), town(9_000, 31)
    assert geo._listed_town(spot, [far, town(9_000, 29.5), near], "springfield") is near
    assert geo._listed_town(replace(spot, kind="area"), [near], "springfield") is near
    for kind, row in (("poi", near), ("city", far), ("city", town(100, 1, sort="PRK")),
                      ("city", town(100, 1, name="Springfield Hill"))):
        assert geo._listed_town(replace(spot, kind=kind), [row], "springfield") is None


# ---------------------------------------------------------------------------
# The same from start to end, with what Wikipedia and the map say
# ---------------------------------------------------------------------------


def on_map(*known: tuple[dict[str, Any], float]) -> list[dict[str, Any]]:
    """The map's answer: how well known it says each of these towns is."""
    return [nominatim_row(row["name"], row["latitude"], row["longitude"], importance=importance, address={
        "city": row["name"], "state": row.get("admin1", ""), "country": row["country"],
        "country_code": row["country_code"].lower()}) for row, importance in known]


async def meant(rows: list[dict[str, Any]], name: str = "Springfield", *, wiki: Any = None, known: Any = offline,
                near: Place | None = None, country: str = "") -> list[str]:
    """Which town a name means, and the others it is named with. (``wiki``: it stands for
    several things, unless something else is said.)"""
    wiki = wiki or wikipedia(wiki_page(name, several=True))
    place, _web = await ask(name, rows, wiki=wiki, on_map=known, near=near, country=country)
    return [said_where(label) for label in (place.label(), *place.others)]


def about(row: dict[str, Any]) -> Any:
    """Wikipedia, with an article about this town."""
    return wikipedia(wiki_page("Springfield", row["latitude"], row["longitude"], about="City", sort="city"))


# A lake that has the name as well, for which it stands on Wikipedia.
LAKE = wikipedia(wiki_page("Springfield", 40.0, 100.0, about="Lake in Asia", country="CN"))


async def test_the_map_says_which_of_the_towns_abroad_is_the_one_people_know() -> None:
    """The Queenstown of South Africa has ten times the people of the one in New Zealand."""
    rows = africa, zealand = towns("Queenstown")
    chicago = somebody("Chicago")
    for wiki in (None, offline):  # (Wikipedia knows several things of the name, or cannot be asked)
        for fame, answer in ((0.575, ["New Zealand", "South Africa"]), (0.565, ["South Africa", "New Zealand"]),
                             (0.375, ["South Africa", "New Zealand"]), (0.365, ["South Africa"])):
            known = on_map((africa, 0.47), (zealand, fame))
            assert await meant(rows, "Queenstown", wiki=wiki, known=known, near=chicago) == answer
        # In New Zealand it only has to be about as well known.
        for fame, answer in ((0.425, ["New Zealand", "South Africa"]), (0.415, ["South Africa", "New Zealand"])):
            known = on_map((africa, 0.47), (zealand, fame))
            assert await meant(rows, "Queenstown", wiki=wiki, known=known, country="NZ") == answer
    # Nobody can ask the map, or it knows neither: the larger one, and one's own is named.
    for nothing in (offline, []):
        assert await meant(rows, "Queenstown", known=nothing, country="NZ") == ["South Africa", "New Zealand"]
        assert await meant(rows, "Queenstown", known=nothing, near=chicago) == ["South Africa"]
    # What is well known next to the town, by another name, says nothing about the town.
    lake = nominatim_row("Lake Wakatipu", zealand["latitude"], zealand["longitude"], sort="water", importance=0.8)
    known = [*on_map((africa, 0.47), (zealand, 0.4)), lake]
    assert await meant(rows, "Queenstown", known=known, near=chicago) == ["South Africa", "New Zealand"]


async def test_the_best_known_town_is_found_wherever_it_is_in_the_list() -> None:
    italy, france, spain = town(200_000, 1, "IT"), town(150_000, 2_000, "FR"), town(140_000, 4_000, "ES")
    known = on_map((italy, 0.6), (france, 0.65), (spain, 0.75))
    assert await meant([italy, france, spain], known=known) == ["Spain", "Italy", "France"]
    # The other well-known ones are named, the best known first, after any at home that is worth a word.
    germany, home = town(130_000, 6_000, "DE"), town(15_000, 9_000, state="Iowa")
    known = on_map((italy, 0.6), (france, 0.57), (spain, 0.59), (germany, 0.58), (home, 0.4))
    assert await meant([italy, france, spain, germany], known=known) == ["Italy", "Spain", "Germany", "France"]
    assert await meant([italy, france, spain, germany, home], known=known, country="US") \
        == ["Italy", "Iowa", "Spain", "Germany"]


async def test_of_two_well_known_towns_at_home_the_one_that_draws_people_most_is_meant() -> None:
    italy = town(900_000, 9_000, "IT")
    far, near = town(30_000, 3_000, state="Iowa"), town(25_000, 1_000, state="Utah")
    known = on_map((italy, 0.6), (far, 0.58), (near, 0.56))
    assert await meant([italy, far, near], known=known, near=HERE) == ["Utah", "Italy", "Iowa"]


async def test_a_town_counts_on_the_map_by_the_name_it_is_called_by() -> None:
    """"Newcastle upon Tyne" is what "Newcastle" means; "Harare" is not what "Salisbury" does."""
    australia, _africa, england = towns("Newcastle")[:3]
    known = on_map((australia, 0.55), (england, 0.66))
    assert await meant([australia, england], "Newcastle", known=known, country="US") == ["England", "New South Wales"]
    harare, france = town(1_500_000, 1, "IT", name="Harare"), town(30_000, 3_000, "FR")
    known = on_map((harare, 0.6), (france, 0.45))
    assert await meant([harare, france], known=known, country="DE") == ["France", "Italy"]


async def test_a_capital_of_a_million_people_is_not_asked_about() -> None:
    capital, france = town(2_000_000, 1, "IT", sort="PPLC"), town(200_000, 4_000, "FR")
    place, web = await ask("Springfield", [capital, france], country="US")
    assert (place.country_code, web.hosts()) == ("IT", ["geocoding-api.open-meteo.com"])
    _place, web = await ask("Springfield", [{**capital, "population": 999_999}, france], country="US")
    assert web.hosts() == ["geocoding-api.open-meteo.com", "en.wikipedia.org", "nominatim.openstreetmap.org"]


async def test_the_near_town_across_the_border_is_named_with_the_one_the_name_stands_for() -> None:
    iowa, canada = town(60_000, 15_000, state="Iowa"), town(5_000, 51, "CA", state="Ontario")
    assert await meant([iowa, canada], wiki=about(iowa), near=HERE) == ["Iowa", "Ontario"]
    assert await meant([iowa, canada], near=HERE) == ["Ontario", "Iowa"]


async def test_a_town_at_home_and_the_smaller_one_abroad_that_a_name_stands_for() -> None:
    italy, home = town(30_000, 1, "IT"), town(25_000, 5_000, state="Iowa")
    # Several things have the name: the one at home. It is about the one in Italy: that one.
    # Nobody can be asked: that one as well.
    assert await meant([italy, home], country="US") == ["Iowa"]
    assert await meant([italy, home], known=[], country="US") == ["Iowa", "Italy"]
    assert await meant([italy, home], wiki=about(italy), country="US") == ["Italy", "Iowa"]
    assert await meant([italy, home], wiki=offline, country="US") == ["Italy", "Iowa"]
    # It is about something else, and nobody knows how well known that is.
    assert await meant([italy, home], wiki=LAKE, country="US") == ["Iowa", "Italy"]
    assert await meant([italy, town(1_500, 5_000, state="Iowa")], wiki=LAKE, country="US") == ["Italy", "Iowa"]
    assert await meant([italy, town(1_499, 5_000, state="Iowa")], wiki=LAKE, country="US") == ["Italy"]
    # It is about a third one: a town at home not much smaller than that is named.
    france = town(25_000, 9_000, "FR")
    for people, answer in ((10_000, ["France", "Iowa"]), (9_999, ["France"])):
        assert await meant([italy, france, town(people, 5_000, state="Iowa")], wiki=about(france),
                           country="US") == answer


async def test_a_small_town_at_home_goes_first_when_the_map_knows_it_as_well() -> None:
    italy, home = town(30_000, 1, "IT"), town(4_000, 5_000, state="Iowa")
    for fame, answer in ((0.355, ["Iowa", "Italy"]), (0.345, ["Italy"])):
        assert await meant([italy, home], known=on_map((italy, 0.45), (home, fame)), country="US") == answer


async def test_a_smaller_near_town_is_named_though_the_map_does_not_know_it() -> None:
    iowa, utah = town(30_000, 5_000, state="Iowa"), town(5_000, 130, state="Utah")
    assert await meant([iowa, utah], known=[], near=HERE) == ["Iowa", "Utah"]
    assert await meant([iowa, {**utah, "longitude": 310 / DEGREE}], known=[], near=HERE) == ["Iowa"]


async def test_the_one_people_elsewhere_mean_is_named_with_the_one_that_is_nearer() -> None:
    """Of three towns at home the near one is meant. The first one of the list is named first:
    without a word about where the user is it would be meant."""
    iowa, utah = town(200_000, 5_000, state="Iowa"), town(110_000, 400, state="Utah")
    texas = town(150_000, 3_000, state="Texas")
    assert await meant([iowa, texas, utah], near=HERE) == ["Utah", "Iowa", "Texas"]
    assert await meant([texas, iowa, utah], near=HERE) == ["Utah", "Texas", "Iowa"]
    # One abroad is the largest, and it is not what is meant elsewhere in the country either.
    italy = town(900_000, 9_000, "IT")
    assert await meant([italy, iowa, utah], near=HERE) == ["Utah", "Italy", "Iowa"]


async def test_the_town_of_the_name_that_is_better_known_at_home_is_not_left_for_a_near_one() -> None:
    """"Canton" from Chicago: Open-Meteo lists the one in Ohio, and the map has the one in
    Illinois around the user, 250 km away and hardly known."""
    ohio, illinois = town(70_000, 600, state="Ohio"), town(13_000, 250, state="Illinois")
    several = wikipedia(wiki_page("Springfield", several=True))

    async def asked(fame: float, near_fame: float, rows: list[dict] | None = None, who: Place = HERE) -> str:
        known = on_map((ohio, fame), (illinois, near_fame))
        place, _web = await ask("Springfield", rows or [ohio, illinois], wiki=several, on_map=known, near=who)
        return said_where(place.label())

    here = [ohio, illinois]
    assert [geo._drawn(here, HERE), geo._standing(ohio, here, "Springfield", HERE)] == [ohio, "town"]
    # The rule itself: a listed town that is less well known goes, one that is better known stays,
    # and so does a thing that is no town of the list.
    around = on_map((illinois, 0.45))
    assert geo._not_outshone(around, 0.46, here, "springfield") == []
    assert geo._not_outshone(around, 0.45, here, "springfield") == around
    assert geo._not_outshone(around, 0.46, [ohio], "springfield") == around
    lake = [nominatim_row("Springfield", 0.0, 250 / DEGREE, category="natural", sort="water", importance=0.42)]
    assert geo._not_outshone(lake, 0.9, here, "springfield") == lake
    assert geo._not_outshone([{**around[0], "lat": None}], 0.9, here, "springfield") == [{**around[0], "lat": None}]
    assert await asked(0.5, 0.45) == "Ohio"


async def test_a_small_town_nearby_is_meant_only_before_one_abroad() -> None:
    """The map has a Bangor 140 km from Chicago, in Michigan, and all the same the name means the
    one in Maine there."""
    ulster = om_row("Bangor", 54.65, -5.67, country_code="GB", country="United Kingdom", admin1="Northern Ireland",
                    population=61_011)
    maine = om_row("Bangor", 44.80, -68.78, admin1="Maine", population=32_391, feature_code="PPLA2")
    michigan = om_row("Bangor", 42.31, -86.11, admin1="Michigan", population=1_885)
    known, chicago = on_map((ulster, 0.56), (maine, 0.53), (michigan, 0.44)), somebody("Chicago")
    assert await meant([ulster, maine, michigan], "Bangor", known=known, near=chicago) \
        == ["Maine", "Northern Ireland", "Michigan"]
    # Cové is a city in Benin, and to somebody in Manchester a small town 260 km away.
    benin = om_row("Cové", 7.22, 2.34, country_code="BJ", country="Benin", population=43_554)
    britain = {"country_code": "GB", "country": "United Kingdom"}
    scotland = om_row("Cove", 57.10, -2.08, admin1="Scotland", population=7_060, **britain)
    england = om_row("Cove", 51.30, -0.79, admin1="England", population=6_548, **britain)
    known = on_map((benin, 0.506), (scotland, 0.431), (england, 0.428))
    assert (await meant([benin, scotland, england], "Cove", known=known, near=somebody("Manchester")))[0] == "England"


async def test_what_italians_call_a_city_is_not_what_a_name_means() -> None:
    """What a real PC showed: "Augusta" was Augsburg in Bavaria, which is "Augusta" in Italian and
    better known than both cities of the name in the United States."""
    maine = om_row("Augusta", 44.31, -69.78, admin1="Maine", population=18_899, feature_code="PPLA")
    georgia = om_row("Augusta", 33.47, -81.98, admin1="Georgia", population=43_459, feature_code="PPLA2")
    sicily = om_row("Augusta", 37.24, 15.22, country_code="IT", country="Italy", admin1="Sicily", population=30_723)
    augsburg = nominatim_row("Augsburg", 48.37, 10.90, importance=0.688, namedetails={
        "name": "Augsburg", "name:it": "Augusta"}, address={"city": "Augsburg", "state": "Bavaria", "country": "Germany",
                                                            "country_code": "de"})
    known = [augsburg, *on_map((georgia, 0.603), (maine, 0.547), (sicily, 0.511))]
    for who in ("Chicago", "Los Angeles", "Atlanta"):
        assert (await meant([maine, georgia, sicily], "Augusta", known=known, near=somebody(who)))[0] == "Georgia"
    assert await meant([maine, georgia, sicily], "Augusta", known=known, near=somebody("Chicago")) == ["Georgia", "Maine"]
    # Whatever else Wikipedia's article of the name is about: a wreck in the North Sea, say.
    wreck = wikipedia(wiki_page("Augusta", 55.0, 4.0, about="German light cruiser"))
    assert (await meant([maine, georgia, sicily], "Augusta", wiki=wreck, known=known, near=somebody("Chicago")))[0] \
        == "Georgia"
    # Where nobody has a town of the name at home, it is what it was: the best known by that name.
    assert await meant([], "Augusta", known=known, near=somebody("Berlin")) == ["Bavaria"]


async def test_a_town_abroad_that_is_written_another_way_gives_way_to_the_big_one_at_home() -> None:
    """Wikipedia leads from "Odessa" to its article "Odesa", and from "St. Petersburg" to "Saint
    Petersburg": what is called just that at home is meant there."""
    ukraine = om_row("Odesa", 46.49, 30.74, country_code="UA", country="Ukraine", admin1="Odesa", population=907_000,
                     feature_code="PPLA")
    texas = om_row("Odessa", 31.85, -102.37, admin1="Texas", population=114_428, feature_code="PPLA2")
    missouri = om_row("Odessa", 39.00, -93.95, admin1="Missouri", population=5_178)

    def article_of(title: str, name: str, row: dict[str, Any]) -> Any:
        return wikipedia(wiki_page(title, row["latitude"], row["longitude"], about="City", sort="city", dim=10_000),
                         leads={name: title} if title != name else None)

    odesa, rows = article_of("Odesa", "Odessa", ukraine), [ukraine, texas, missouri]
    assert await meant(rows, "Odessa", wiki=odesa, near=somebody("Chicago")) == ["Texas", "Ukraine"]
    # Were the article called that itself, the one abroad would be meant, as Birmingham is England's.
    assert (await meant(rows, "Odessa", wiki=article_of("Odessa", "Odessa", ukraine), near=somebody("Chicago")))[0] \
        == "Ukraine"
    # Beside one many times its size it takes a big town at home, and one that is called just that.
    huge = {**ukraine, "population": 3_000_000}
    for other, answer in (({**texas, "population": 100_000}, "Texas"), ({**texas, "population": 99_999}, "Ukraine"),
                          ({**texas, "name": "Odessa Heights"}, "Ukraine")):
        assert (await meant([huge, other, missouri], "Odessa", wiki=odesa, country="US"))[0] == answer
    # Elsewhere nothing changes, nor where the article is about the one at home.
    assert (await meant(rows, "Odessa", wiki=odesa, near=somebody("Berlin"))) == ["Ukraine"]
    lead = article_of("Odessa, Texas", "Odessa", texas)
    assert (await meant(rows, "Odessa", wiki=lead, near=somebody("Chicago")))[0] == "Texas"
    # A city that has the name in a longer one is not called that: Kingston upon Hull, in London.
    jamaica = om_row("Kingston", 18.0, -76.79, country_code="JM", country="Jamaica", population=937_700,
                     feature_code="PPLC")
    hull = om_row("Kingston upon Hull", 53.74, -0.34, country_code="GB", country="United Kingdom", admin1="England",
                  population=314_018)
    lead = article_of("Kingston, Jamaica", "Kingston", jamaica)
    assert (await meant([jamaica, hull], "Kingston", wiki=lead, near=somebody("London")))[0] == "Jamaica"
    # Where the article is about one at home already, the others are named as ever.
    lead = article_of("Dayton, Ohio", "Dayton", towns("Dayton")[0])
    assert await meant(towns("Dayton"), "Dayton", wiki=lead, near=somebody("San Francisco")) == ["Ohio", "Nevada"]
    # Two at home: the larger one of them.
    iowa = {**texas, "latitude": 42.0, "longitude": -93.0, "admin1": "Iowa", "population": 150_000}
    assert await meant([ukraine, texas, iowa], "Odessa", wiki=odesa, near=somebody("Los Angeles")) == ["Iowa", "Ukraine"]

    florida = om_row("St. Petersburg", 27.77, -82.68, admin1="Florida", population=257_083, id=1)
    russia = om_row("St Petersburg", 59.94, 30.31, country_code="RU", country="Russia", admin1="St.-Petersburg",
                    population=5_351_935, feature_code="PPLA", id=2)

    async def saint(typed: str, who: str) -> list[str]:
        title = "Saint Petersburg"
        web = (FakeNet().on(geo.OPEN_METEO_GEOCODE, {"results": [florida]}, name="St. Petersburg")
               .on(geo.OPEN_METEO_GEOCODE, {"results": [russia]}, name="St Petersburg")
               .on(geo.OPEN_METEO_GEOCODE, {"results": [russia]}, name=title)
               .on(geo.WIKIPEDIA_API, article_of(title, typed, russia)).on(geo.NOMINATIM_SEARCH, offline))
        place = await Geo(fetcher(web)).geocode(typed, near=somebody(who))
        return [said_where(label) for label in (place.label(), *place.others)]

    assert await saint("St. Petersburg", "Chicago") == await saint("St Petersburg", "Chicago") == ["Florida", "Russia"]
    assert await saint("St. Petersburg", "Berlin") == await saint("St Petersburg", "Berlin") == ["Russia"]
    # Written in full it is the article's own name: the one in Russia, and the one in Florida is named.
    assert await saint("Saint Petersburg", "Chicago") == ["Russia", "Florida"]


async def test_the_larger_town_at_home_is_named_with_the_nearer_one_when_it_is_as_well_known() -> None:
    iowa, utah = town(30_000, 5_000, state="Iowa"), town(25_000, 400, state="Utah")
    for fame in (0.45, 0.35):  # (it is larger, so it is named however little known)
        assert await meant([iowa, utah], known=on_map((iowa, fame), (utah, 0.5)), near=HERE) == ["Utah", "Iowa"]
    assert await meant([iowa, utah], known=on_map((utah, 0.5)), near=HERE) == ["Utah", "Iowa"]
    iowa = {**iowa, "population": 24_000}
    for fame, answer in ((0.45, ["Utah", "Iowa"]), (0.35, ["Utah"])):
        assert await meant([iowa, utah], known=on_map((iowa, fame), (utah, 0.5)), near=HERE) == answer


async def test_a_sight_far_away_is_named_with_the_town_near_the_user() -> None:
    """The name stands for a lake in Asia that everybody knows."""
    famous = [nominatim_row("Springfield", 40.0, 100.0, category="natural", sort="water", importance=0.9,
                            address={"country": "China", "country_code": "cn"})]
    italy, close = town(30_000, 5_000, "IT"), town(5_000, 130, state="Utah")
    assert await meant([italy, close], wiki=LAKE, known=famous, near=HERE) == ["China", "Utah"]
    assert await meant([italy], wiki=LAKE, known=famous, near=HERE) == ["China"]
    # One near the user, across the border, is what they mean: nothing needs saying.
    sight = wikipedia(wiki_page("Springfield", 0.0, 100 / DEGREE, about="Lake in Ontario", country="CA"))
    famous = [nominatim_row("Springfield", 0.0, 100 / DEGREE, category="natural", sort="water", importance=0.9,
                            address={"country": "Canada", "country_code": "ca"})]
    assert await meant([town(30_000, 4_000, state="Iowa")], wiki=sight, known=famous, near=HERE) == ["Canada"]


async def test_an_island_the_name_stands_for_stays_ahead_of_a_town_at_home() -> None:
    """Bali is in Indonesia for somebody in Delhi, too, though a town of 297,000 people in India
    has the name."""
    india = om_row("Bāli", 22.6486, 88.3412, country_code="IN", country="India", admin1="West Bengal", population=296_973)
    island = om_row("Bali", -8.3333, 115.0, country_code="ID", country="Indonesia", admin1="Bali", population=4_225_384,
                    feature_code="ISL")
    page = wikipedia(wiki_page("Bali", -8.335, 115.0881, about="Island in Indonesia", sort="isle", dim=100_000, country="ID"))
    assert await meant([india, island], "Bali", wiki=page, near=somebody("Delhi")) == ["Indonesia", "India"]
    assert await meant([india, island], "Bali", wiki=page, near=somebody("Chicago")) == ["Indonesia"]
    # A small one, too; and a town at home not much smaller is worth a word.
    small, home = town(9_000, 1, "IT", sort="ISL"), town(4_000, 5_000, state="Iowa")
    assert await meant([small, home], wiki=about(small), country="US") == ["Italy", "Iowa"]


async def test_a_better_known_town_abroad_is_named_with_the_one_at_home() -> None:
    """Banff is in Alberta for somebody in London, too: the map says so, and Open-Meteo knows the
    time there."""
    alberta = om_row("Banff", 51.1762, -115.5698, country_code="CA", country="Canada", admin1="Alberta", population=8_305,
                     timezone="America/Edmonton")
    scotland = om_row("Banff", 57.6648, -2.5296, country_code="GB", country="United Kingdom", admin1="Scotland",
                      population=4_000, timezone="Europe/London")
    wiki, known = wikipedia(wiki_page("Banff", several=True)), on_map((alberta, 0.539), (scotland, 0.42))
    for row in known:  # (the map draws a town as an area)
        row.update(category="boundary", type="administrative")
    place, _web = await ask("Banff", [alberta, scotland], wiki=wiki, on_map=known, near=somebody("London"))
    assert (place.region, place.timezone, place.others) == ("Alberta", "America/Edmonton", (
        "Banff, Scotland, United Kingdom",))
    assert await meant([alberta, scotland], "Banff", known=known, near=somebody("Chicago")) == ["Alberta"]
    # Were it about as well known, the one at home would be meant.
    known = on_map((alberta, 0.539), (scotland, 0.495))
    assert await meant([alberta, scotland], "Banff", known=known, near=somebody("London")) == ["Scotland", "Alberta"]
    # Nobody in Lyon has to hear of the one abroad that is not it.
    known = on_map((alberta, 0.3), (scotland, 0.55))
    assert await meant([alberta, scotland], "Banff", known=known, near=somebody("Lyon")) == ["Scotland"]


async def test_the_pick_is_named_with_a_better_known_town_when_it_is_near_or_of_some_size() -> None:
    france = town(15_000, 9_000, "FR")
    near, hamlet = town(3_000, 90, "CA", state="Ontario"), town(700, 5_000, state="Iowa")
    known = on_map((france, 0.55), (near, 0.3), (hamlet, 0.3))
    assert await meant([france, near], known=known, near=HERE) == ["France", "Ontario"]
    assert await meant([hamlet, france], known=known, country="US") == ["France"]
    assert await meant([{**hamlet, "population": 750}, france], known=known, country="US") == ["France", "Iowa"]


async def test_the_falls_are_on_the_users_own_side_of_the_border() -> None:
    ontario = om_row("Niagara Falls", 43.10, -79.07, country_code="CA", country="Canada", admin1="Ontario",
                     population=88_071)
    york = om_row("Niagara Falls", 43.09, -79.06, admin1="New York", population=48_632)
    for who, answer in (("Chicago", ["New York"]), ("Toronto", ["Ontario"]), ("London", ["Ontario"])):
        assert await meant([ontario, york], "Niagara Falls", near=somebody(who)) == answer


async def test_a_name_with_a_word_in_brackets_leads_when_it_is_listed_first() -> None:
    """Open-Meteo calls it "Halle (Saale)", and two smaller towns Halle."""
    assert await meant(towns("Halle"), "Halle") == ["Saxony-Anhalt"]
