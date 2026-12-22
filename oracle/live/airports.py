"""The airports people travel through, and which one some words mean.

No service that Oracle asks can tell which airport is meant by "Chicago airport" or "the
airport". Open-Meteo's geocoder and the map know airports by their full names and codes:
"O'Hare" is a neighbourhood of Chicago to them, "Austin airport" an airstrip in Nevada (seen in
December 2026), and nothing says that O'Hare is the large airport of Chicago and Midway the
smaller one. So the airports with airline service that people are likely to name are listed
here, with the towns they are the airports of and about how busy they are. The list only chooses
the airport: its exact point, state and time zone are looked up by its code
(``Geo._airport_place``), and the point here is used when nobody answers.

* ``read(words)``: which airport, or the airport of which town, some words name (None: they are
  not about an airport).
* ``around(lat, lon)``: the airports around a point, the one that most people there use first.

The list was written by hand in December 2026. The points are the middle of the airfields, good
to about a kilometre; the sizes are millions of passengers a year, roughly, and only their order
of magnitude matters.

Dependency rule: this module imports the standard library, ``oracle.live.terminals`` and
``oracle.live.words``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from functools import cache

from oracle.live.terminals import told
from oracle.live.words import norm, without_codes

__all__ = ["Airport", "Said", "around", "at_one", "coded", "drawn", "listed", "read"]

REACH_KM = 150.0  # an airport this close can be the one people use
TOWN_KM = 100.0  # people this close to one call it by the name it has around there ("Midway")
FLOOR_KM = 30.0  # people do not mind which of two airports is nearer when both are closer than this
MAX_CHARS = 200  # words that are longer than this are no airport's name
MOST_TAKEN = 3  # "Kennedy airport Terminal 4 departures (JFK)"

# Code, latitude, longitude, millions of passengers a year, name = the towns (and islands) it is
# the airport of, the main one first. "Airport" is left out at the end of a name.
_LIST = {
    "US": """
ATL 33.641 -84.427 108 Hartsfield-Jackson Atlanta International = Atlanta
DFW 32.897 -97.038 88 Dallas/Fort Worth International = Dallas; Fort Worth; Irving; Plano; Grapevine
DAL 32.847 -96.852 18 Dallas Love Field = Dallas
DEN 39.862 -104.673 82 Denver International = Denver; Aurora
ORD 41.979 -87.905 80 O'Hare International = Chicago
MDW 41.786 -87.752 21 Midway International = Chicago
LAX 33.943 -118.408 77 Los Angeles International = Los Angeles; Beverly Hills; Malibu; Culver City
BUR 34.201 -118.359 6.5 Hollywood Burbank = Burbank; Hollywood; Glendale; Pasadena; Los Angeles
SNA 33.676 -117.868 11 John Wayne = Santa Ana; Orange County; Irvine; Anaheim; Costa Mesa; Newport Beach
LGB 33.818 -118.152 4 Long Beach = Long Beach
ONT 34.056 -117.601 7 Ontario International = Ontario; Riverside; San Bernardino; Rancho Cucamonga
JFK 40.640 -73.779 63 John F. Kennedy International = New York City; New York; NYC; NY; Queens; Brooklyn; Manhattan
LGA 40.777 -73.873 33 LaGuardia = New York City; New York; NYC; NY; Queens; Manhattan; Bronx
EWR 40.693 -74.169 49 Newark Liberty International = Newark; New York City; New York; NYC; NY; Jersey City; Manhattan
HPN 41.067 -73.708 2.3 Westchester County = White Plains; Westchester
ISP 40.795 -73.100 1.3 Long Island MacArthur = Islip; Long Island; Ronkonkoma
SWF 41.504 -74.105 0.4 New York Stewart International = Newburgh
SFO 37.619 -122.375 52 San Francisco International = San Francisco
OAK 37.721 -122.221 11 Oakland San Francisco Bay = Oakland; Berkeley; San Francisco
SJC 37.363 -121.929 12 San Jose Mineta International = San Jose; Santa Clara; Sunnyvale; Santa Cruz; Silicon Valley
SEA 47.449 -122.309 52 Seattle-Tacoma International = Seattle; Tacoma; SeaTac; Bellevue
PAE 47.906 -122.282 0.9 Paine Field = Everett
LAS 36.080 -115.152 58 Harry Reid International = Las Vegas; Paradise; Henderson
CLT 35.214 -80.943 58 Charlotte Douglas International = Charlotte
MCO 28.429 -81.309 57 Orlando International = Orlando; Lake Buena Vista; Disney World; Walt Disney World
SFB 28.778 -81.238 2.9 Orlando Sanford International = Sanford; Orlando
MIA 25.793 -80.291 56 Miami International = Miami; Miami Beach
FLL 26.073 -80.153 35 Fort Lauderdale-Hollywood International = Fort Lauderdale; Hollywood; Miami
PBI 26.683 -80.096 8.5 Palm Beach International = West Palm Beach; Palm Beach
PHX 33.434 -112.012 52 Phoenix Sky Harbor International = Phoenix; Tempe
AZA 33.308 -111.655 2 Phoenix-Mesa Gateway = Mesa; Phoenix; Gilbert
IAH 29.984 -95.341 48 George Bush Intercontinental = Houston; The Woodlands
HOU 29.645 -95.279 14 William P. Hobby = Houston
BOS 42.364 -71.005 43 Logan International = Boston; Cambridge
MSP 44.882 -93.222 37 Minneapolis-Saint Paul International = Minneapolis; Saint Paul; Bloomington; Twin Cities
DTW 42.212 -83.353 33 Detroit Metropolitan Wayne County = Detroit; Dearborn
PHL 39.872 -75.241 31 Philadelphia International = Philadelphia
SLC 40.788 -111.978 28 Salt Lake City International = Salt Lake City; Park City
BWI 39.175 -76.668 27 Baltimore/Washington International = Baltimore; Washington
DCA 38.852 -77.038 26 Ronald Reagan Washington National = Arlington; Washington; Alexandria
IAD 38.944 -77.456 27 Washington Dulles International = Dulles; Washington; Reston
SAN 32.734 -117.190 25 San Diego International = San Diego; La Jolla
TPA 27.976 -82.533 25 Tampa International = Tampa
PIE 27.910 -82.687 2.5 St. Pete-Clearwater International = St. Petersburg; Clearwater
BNA 36.124 -86.678 24 Nashville International = Nashville
AUS 30.195 -97.670 22 Austin-Bergstrom International = Austin
HNL 21.320 -157.924 21 Daniel K. Inouye International = Honolulu; Waikiki; Oahu
OGG 20.899 -156.430 7.5 Kahului = Kahului; Maui; Lahaina; Kihei
KOA 19.739 -156.046 4 Ellison Onizuka Kona International = Kailua-Kona; Kona
LIH 21.976 -159.339 3.7 Lihue = Lihue; Kauai
ITO 19.721 -155.048 1.6 Hilo International = Hilo
PDX 45.589 -122.597 17 Portland International = Portland; Beaverton
STL 38.748 -90.370 16 St. Louis Lambert International = St. Louis
RDU 35.878 -78.787 15 Raleigh-Durham International = Raleigh; Durham; Chapel Hill; Cary
SMF 38.695 -121.591 13.6 Sacramento International = Sacramento
MSY 29.993 -90.258 13 Louis Armstrong New Orleans International = New Orleans; Metairie; Kenner
MCI 39.298 -94.714 12 Kansas City International = Kansas City
SAT 29.534 -98.470 11 San Antonio International = San Antonio
RSW 26.536 -81.755 11 Southwest Florida International = Fort Myers; Cape Coral
CLE 41.412 -81.850 10 Cleveland Hopkins International = Cleveland
IND 39.717 -86.294 10.5 Indianapolis International = Indianapolis
PIT 40.492 -80.233 10 Pittsburgh International = Pittsburgh
CVG 39.049 -84.668 9 Cincinnati/Northern Kentucky International = Hebron; Cincinnati; Covington
CMH 39.998 -82.892 9 John Glenn Columbus International = Columbus
JAX 30.494 -81.688 7.6 Jacksonville International = Jacksonville
MKE 42.947 -87.897 6.3 Milwaukee Mitchell International = Milwaukee
BDL 41.939 -72.683 6.3 Bradley International = Hartford; Windsor Locks; Springfield
ANC 61.174 -149.996 5.6 Ted Stevens Anchorage International = Anchorage
FAI 64.815 -147.856 1.1 Fairbanks International = Fairbanks
JNU 58.355 -134.576 0.9 Juneau International = Juneau
KTN 55.356 -131.714 0.3 Ketchikan International = Ketchikan
ABQ 35.040 -106.609 5.3 Albuquerque International Sunport = Albuquerque
SAF 35.617 -106.089 0.3 Santa Fe Regional = Santa Fe
OMA 41.303 -95.894 5 Eppley Airfield = Omaha
BOI 43.564 -116.223 5 Boise = Boise
MEM 35.042 -89.977 4.7 Memphis International = Memphis
RIC 37.505 -77.320 5 Richmond International = Richmond
ORF 36.895 -76.201 4.9 Norfolk International = Norfolk; Virginia Beach; Chesapeake
PHF 37.132 -76.493 0.15 Newport News/Williamsburg International = Newport News; Williamsburg
RNO 39.499 -119.768 4.7 Reno-Tahoe International = Reno; Sparks; Lake Tahoe
SDF 38.174 -85.736 4.6 Louisville Muhammad Ali International = Louisville
OKC 35.393 -97.601 4.5 Will Rogers International = Oklahoma City
TUL 36.198 -95.888 3.2 Tulsa International = Tulsa
BUF 42.941 -78.732 4.7 Buffalo Niagara International = Buffalo
ROC 43.119 -77.672 2.5 Frederick Douglass Greater Rochester International = Rochester
SYR 43.111 -76.106 3 Syracuse Hancock International = Syracuse
ALB 42.748 -73.803 2.9 Albany International = Albany; Troy
TUS 32.116 -110.941 3.9 Tucson International = Tucson
FLG 35.138 -111.671 0.2 Flagstaff Pulliam = Flagstaff
ELP 31.807 -106.378 4 El Paso International = El Paso
PVD 41.724 -71.428 4 Rhode Island T. F. Green International = Providence; Warwick
MHT 42.933 -71.436 1.3 Manchester-Boston Regional = Manchester
PWM 43.646 -70.309 2.2 Portland International Jetport = Portland
BTV 44.472 -73.153 1.4 Burlington International = Burlington
BGR 44.807 -68.828 0.7 Bangor International = Bangor
GRR 42.881 -85.523 3.9 Gerald R. Ford International = Grand Rapids
LAN 42.779 -84.587 0.3 Capital Region International = Lansing; East Lansing
FNT 42.965 -83.744 0.4 Bishop International = Flint
MBS 43.533 -84.080 0.15 MBS International = Saginaw; Midland; Bay City
AZO 42.235 -85.552 0.15 Kalamazoo/Battle Creek International = Kalamazoo; Battle Creek
TVC 44.741 -85.582 0.7 Cherry Capital = Traverse City
DSM 41.534 -93.663 3.1 Des Moines International = Des Moines; Ames
CID 41.885 -91.711 1.4 The Eastern Iowa = Cedar Rapids; Iowa City
MLI 41.449 -90.508 0.6 Quad Cities International = Moline; Davenport; Rock Island; Quad Cities
MSN 43.140 -89.338 2.3 Dane County Regional = Madison
GRB 44.485 -88.130 0.6 Green Bay Austin Straubel International = Green Bay
ATW 44.258 -88.519 0.9 Appleton International = Appleton; Oshkosh
RST 43.908 -92.500 0.2 Rochester International = Rochester
DLH 46.842 -92.194 0.3 Duluth International = Duluth
FAR 46.921 -96.816 1 Hector International = Fargo; Moorhead
BIS 46.773 -100.746 0.6 Bismarck = Bismarck
FSD 43.582 -96.742 1.2 Sioux Falls Regional = Sioux Falls
RAP 44.045 -103.057 0.7 Rapid City Regional = Rapid City; Mount Rushmore
LNK 40.851 -96.759 0.3 Lincoln = Lincoln
ICT 37.650 -97.433 1.8 Wichita Dwight D. Eisenhower National = Wichita
XNA 36.282 -94.307 2.2 Northwest Arkansas National = Bentonville; Fayetteville; Rogers; Springdale
LIT 34.729 -92.224 2.4 Bill and Hillary Clinton National = Little Rock
SGF 37.246 -93.389 1.3 Springfield-Branson National = Springfield; Branson
COU 38.818 -92.220 0.2 Columbia Regional = Columbia
PIA 40.664 -89.693 0.7 General Wayne A. Downing Peoria International = Peoria
BMI 40.477 -88.916 0.35 Central Illinois Regional = Bloomington; Normal
SPI 39.844 -89.678 0.1 Abraham Lincoln Capital = Springfield
CMI 40.039 -88.278 0.2 University of Illinois Willard = Champaign; Urbana
RFD 42.195 -89.097 0.25 Chicago Rockford International = Rockford
SBN 41.709 -86.317 0.9 South Bend International = South Bend
FWA 40.978 -85.195 0.8 Fort Wayne International = Fort Wayne
EVV 38.037 -87.532 0.4 Evansville Regional = Evansville
DAY 39.902 -84.219 1.3 James M. Cox Dayton International = Dayton
TOL 41.587 -83.808 0.2 Eugene F. Kranz Toledo Express = Toledo
CAK 40.916 -81.442 0.8 Akron-Canton = Akron; Canton
LEX 38.036 -84.606 1.4 Blue Grass = Lexington
TRI 36.475 -82.407 0.4 Tri-Cities = Blountville; Bristol; Kingsport; Johnson City; Tri-Cities
TYS 35.811 -83.994 3 McGhee Tyson = Knoxville; Gatlinburg; Pigeon Forge
CHA 35.035 -85.204 1 Chattanooga Metropolitan = Chattanooga
BHM 33.563 -86.753 3.2 Birmingham-Shuttlesworth International = Birmingham
HSV 34.637 -86.775 1.5 Huntsville International = Huntsville; Decatur
MGM 32.301 -86.394 0.3 Montgomery Regional = Montgomery
MOB 30.691 -88.243 0.5 Mobile Regional = Mobile
PNS 30.473 -87.187 2.9 Pensacola International = Pensacola
VPS 30.483 -86.525 1.6 Destin-Fort Walton Beach = Destin; Fort Walton Beach
ECP 30.357 -85.795 1.7 Northwest Florida Beaches International = Panama City; Panama City Beach
TLH 30.397 -84.350 0.9 Tallahassee International = Tallahassee
GNV 29.690 -82.272 0.6 Gainesville Regional = Gainesville
DAB 29.180 -81.058 0.7 Daytona Beach International = Daytona Beach
MLB 28.103 -80.645 0.7 Melbourne Orlando International = Melbourne
SRQ 27.395 -82.554 4.3 Sarasota-Bradenton International = Sarasota; Bradenton
EYW 24.556 -81.760 1.3 Key West International = Key West
SAV 32.128 -81.202 4 Savannah/Hilton Head International = Savannah; Hilton Head Island; Hilton Head
CHS 32.899 -80.041 6.2 Charleston International = Charleston; North Charleston
MYR 33.680 -78.928 3.4 Myrtle Beach International = Myrtle Beach
CAE 33.939 -81.120 1.2 Columbia Metropolitan = Columbia
GSP 34.896 -82.219 2.8 Greenville-Spartanburg International = Greenville; Spartanburg
AVL 35.436 -82.542 2.2 Asheville Regional = Asheville
GSO 36.098 -79.937 2 Piedmont Triad International = Greensboro; Winston-Salem; High Point
ILG 39.679 -75.607 0.3 Wilmington = New Castle; Wilmington
ILM 34.271 -77.903 1.5 Wilmington International = Wilmington
FAY 34.991 -78.880 0.4 Fayetteville Regional = Fayetteville
ROA 37.325 -79.975 0.7 Roanoke-Blacksburg Regional = Roanoke; Blacksburg
CHO 38.139 -78.453 0.7 Charlottesville-Albemarle = Charlottesville
CRW 38.373 -81.593 0.4 West Virginia International Yeager = Charleston
MDT 40.193 -76.763 1.4 Harrisburg International = Harrisburg; Hershey
ABE 40.652 -75.441 0.9 Lehigh Valley International = Allentown; Bethlehem
AVP 41.338 -75.723 0.6 Wilkes-Barre/Scranton International = Scranton; Wilkes-Barre
ERI 42.083 -80.174 0.2 Erie International = Erie
ACY 39.458 -74.577 1 Atlantic City International = Atlantic City
TTN 40.277 -74.813 0.8 Trenton-Mercer = Trenton
ACK 41.253 -70.060 0.3 Nantucket Memorial = Nantucket
MVY 41.393 -70.614 0.15 Martha's Vineyard = Vineyard Haven; Martha's Vineyard
ORH 42.267 -71.876 0.2 Worcester Regional = Worcester
HVN 41.264 -72.887 1.2 Tweed New Haven = New Haven
COS 38.806 -104.701 2.4 Colorado Springs = Colorado Springs
ASE 39.223 -106.869 0.6 Aspen/Pitkin County = Aspen
EGE 39.643 -106.918 0.45 Eagle County Regional = Vail; Eagle
GJT 39.122 -108.527 0.5 Grand Junction Regional = Grand Junction
DRO 37.152 -107.754 0.4 Durango-La Plata County = Durango
JAC 43.607 -110.738 1 Jackson Hole = Jackson; Jackson Hole
BZN 45.777 -111.153 2.6 Bozeman Yellowstone International = Bozeman
BIL 45.808 -108.543 0.9 Billings Logan International = Billings
MSO 46.916 -114.091 1 Missoula Montana = Missoula
GTF 47.482 -111.371 0.4 Great Falls International = Great Falls
FCA 48.311 -114.256 1 Glacier Park International = Kalispell; Whitefish
GEG 47.620 -117.534 4.2 Spokane International = Spokane
PSC 46.265 -119.119 0.9 Tri-Cities = Pasco; Kennewick; Richland; Tri-Cities
BLI 48.793 -122.538 0.7 Bellingham International = Bellingham
EUG 44.123 -123.219 1.8 Eugene = Eugene
MFR 42.374 -122.873 1 Rogue Valley International-Medford = Medford
RDM 44.254 -121.150 1.2 Redmond Municipal = Redmond; Bend
FAT 36.776 -119.718 2.5 Fresno Yosemite International = Fresno
BFL 35.434 -119.057 0.3 Meadows Field = Bakersfield
SBA 34.426 -119.840 1.3 Santa Barbara = Santa Barbara; Goleta
SBP 35.237 -120.642 0.65 San Luis Obispo County = San Luis Obispo
MRY 36.587 -121.843 0.55 Monterey Regional = Monterey; Carmel
STS 38.509 -122.813 0.65 Charles M. Schulz-Sonoma County = Santa Rosa; Sonoma
PSP 33.830 -116.507 3.2 Palm Springs International = Palm Springs; Palm Desert
LBB 33.664 -101.823 1 Lubbock Preston Smith International = Lubbock
AMA 35.219 -101.706 0.65 Rick Husband Amarillo International = Amarillo
MAF 31.943 -102.202 1.4 Midland International Air and Space Port = Midland; Odessa
CRP 27.770 -97.501 0.6 Corpus Christi International = Corpus Christi
HRL 26.229 -97.654 0.8 Valley International = Harlingen
MFE 26.176 -98.239 0.8 McAllen International = McAllen
BRO 25.907 -97.426 0.2 Brownsville South Padre Island International = Brownsville; South Padre Island
LRD 27.544 -99.462 0.2 Laredo International = Laredo
SHV 32.447 -93.826 0.6 Shreveport Regional = Shreveport; Bossier City
BTR 30.533 -91.150 0.7 Baton Rouge Metropolitan = Baton Rouge
LFT 30.205 -91.988 0.4 Lafayette Regional = Lafayette
JAN 32.311 -90.076 1.3 Jackson-Medgar Wiley Evers International = Jackson
GPT 30.407 -89.070 0.7 Gulfport-Biloxi International = Gulfport; Biloxi
AGS 33.370 -81.965 0.6 Augusta Regional = Augusta
""",
    "PR": """
SJU 18.439 -66.002 13 Luis Muñoz Marín International = San Juan; Carolina
BQN 18.495 -67.129 0.7 Rafael Hernández International = Aguadilla
""",
    "VI": """
STT 18.337 -64.973 1.6 Cyril E. King = Charlotte Amalie; Saint Thomas
STX 17.702 -64.799 0.6 Henry E. Rohlsen = Christiansted; Saint Croix
""",
    "GU": """
GUM 13.484 144.796 2 Antonio B. Won Pat International = Hagåtña; Tamuning; Guam
""",
    "MP": """
SPN 15.119 145.729 0.5 Saipan International = Saipan
""",
    "CA": """
YYZ 43.677 -79.631 45 Toronto Pearson International = Toronto; Mississauga; Brampton
YTZ 43.628 -79.396 2 Billy Bishop Toronto City = Toronto
YHM 43.174 -79.935 0.9 John C. Munro Hamilton International = Hamilton
YKF 43.461 -80.379 0.3 Region of Waterloo International = Waterloo; Kitchener
YXU 43.036 -81.154 0.3 London International = London
YOW 45.323 -75.669 4.3 Ottawa Macdonald-Cartier International = Ottawa; Gatineau
YUL 45.468 -73.741 21 Montréal-Trudeau International = Montreal; Dorval; Laval
YQB 46.791 -71.393 1.7 Québec City Jean Lesage International = Quebec City; Quebec
YVR 49.194 -123.184 25 Vancouver International = Vancouver; Richmond; Burnaby
YYJ 48.647 -123.426 1.8 Victoria International = Victoria
YLW 49.956 -119.378 2 Kelowna International = Kelowna
YYC 51.122 -114.013 18 Calgary International = Calgary
YEG 53.310 -113.580 7.5 Edmonton International = Edmonton
YWG 49.910 -97.240 4.1 Winnipeg Richardson International = Winnipeg
YXE 52.171 -106.700 1.4 Saskatoon Diefenbaker International = Saskatoon
YQR 50.432 -104.666 1.1 Regina International = Regina
YQT 48.372 -89.324 0.7 Thunder Bay International = Thunder Bay
YHZ 44.881 -63.509 3.7 Halifax Stanfield International = Halifax; Dartmouth
YYT 47.619 -52.752 1.3 St. John's International = St. John's
YQM 46.112 -64.679 0.6 Greater Moncton Roméo LeBlanc International = Moncton
YFC 45.869 -66.537 0.35 Fredericton International = Fredericton
YYG 46.290 -63.121 0.4 Charlottetown = Charlottetown
YXY 60.710 -135.067 0.35 Erik Nielsen Whitehorse International = Whitehorse
YZF 62.463 -114.440 0.45 Yellowknife = Yellowknife
""",
    "MX": """
MEX 19.436 -99.072 45 Benito Juárez International = Mexico City
NLU 19.745 -99.026 6 Felipe Ángeles International = Zumpango; Mexico City
CUN 21.037 -86.877 30 Cancún International = Cancún; Playa del Carmen
TQO 20.169 -87.660 1.3 Tulum International = Tulum
CZM 20.522 -86.926 0.7 Cozumel International = Cozumel
GDL 20.522 -103.311 18 Guadalajara International = Guadalajara
MTY 25.778 -100.107 14 Monterrey International = Monterrey
TIJ 32.541 -116.970 13 Tijuana International = Tijuana
SJD 23.152 -109.721 7.5 Los Cabos International = Cabo San Lucas; San José del Cabo; Los Cabos
PVR 20.680 -105.254 6.8 Puerto Vallarta International = Puerto Vallarta
MID 20.937 -89.658 3.7 Mérida International = Mérida
OAX 17.000 -96.727 1.6 Oaxaca International = Oaxaca; Oaxaca City
MZT 23.161 -106.266 1.7 Mazatlán International = Mazatlán
QRO 20.617 -100.186 1.9 Querétaro Intercontinental = Querétaro; Santiago de Querétaro
BJX 20.993 -101.481 3 Guanajuato International = León; Guanajuato; Silao
""",
    "GT": """
GUA 14.583 -90.527 3.6 La Aurora International = Guatemala City; Antigua Guatemala
""",
    "SV": """
SAL 13.441 -89.056 4.5 El Salvador International = San Salvador
""",
    "BZ": """
BZE 17.539 -88.308 1 Philip S. W. Goldson International = Belize City
""",
    "HN": """
SAP 15.453 -87.924 1 Ramón Villeda Morales International = San Pedro Sula
""",
    "NI": """
MGA 12.141 -86.168 1 Augusto C. Sandino International = Managua
""",
    "CR": """
SJO 9.994 -84.209 5.5 Juan Santamaría International = San José; Alajuela
LIR 10.593 -85.544 1.8 Guanacaste International = Liberia
""",
    "PA": """
PTY 9.071 -79.384 18 Tocumen International = Panama City
""",
    "CU": """
HAV 22.989 -82.409 4 José Martí International = Havana
VRA 23.034 -81.435 1.5 Juan Gualberto Gómez = Varadero; Matanzas
""",
    "BS": """
NAS 25.039 -77.466 4.2 Lynden Pindling International = Nassau
""",
    "JM": """
MBJ 18.504 -77.913 5 Sangster International = Montego Bay; Negril; Ocho Rios
KIN 17.936 -76.788 1.8 Norman Manley International = Kingston
""",
    "DO": """
PUJ 18.567 -68.363 9 Punta Cana International = Punta Cana; Bávaro
SDQ 18.430 -69.669 5.5 Las Américas International = Santo Domingo
STI 19.406 -70.605 2 Cibao International = Santiago de los Caballeros
""",
    "TC": """
PLS 21.774 -72.266 1.2 Howard Hamilton International = Providenciales
""",
    "KY": """
GCM 19.293 -81.358 1.3 Owen Roberts International = George Town; Grand Cayman
""",
    "BM": """
BDA 32.364 -64.679 0.8 L. F. Wade International = Hamilton; Saint George; Bermuda
""",
    "AW": """
AUA 12.501 -70.015 3 Queen Beatrix International = Oranjestad; Aruba
""",
    "CW": """
CUR 12.189 -68.960 1.7 Curaçao International = Willemstad; Curaçao
""",
    "SX": """
SXM 18.041 -63.109 1.5 Princess Juliana International = Philipsburg; Marigot
""",
    "AG": """
ANU 17.137 -61.793 0.8 V. C. Bird International = St. John's; Antigua
""",
    "LC": """
UVF 13.733 -60.953 0.5 Hewanorra International = Vieux Fort; Castries; Soufrière
""",
    "BB": """
BGI 13.075 -59.493 2 Grantley Adams International = Bridgetown
""",
    "GP": """
PTP 16.265 -61.532 2 Pointe-à-Pitre International = Pointe-à-Pitre; Les Abymes
""",
    "MQ": """
FDF 14.591 -61.003 1.9 Martinique Aimé Césaire International = Fort-de-France
""",
    "TT": """
POS 10.595 -61.337 2 Piarco International = Port of Spain
""",
    "BR": """
GRU -23.432 -46.470 43 São Paulo/Guarulhos International = São Paulo; Guarulhos
CGH -23.626 -46.656 22 São Paulo Congonhas = São Paulo
VCP -23.007 -47.135 12 Viracopos International = Campinas
GIG -22.810 -43.251 14 Rio de Janeiro/Galeão International = Rio de Janeiro; Niterói
SDU -22.910 -43.163 6 Santos Dumont = Rio de Janeiro
BSB -15.869 -47.921 15 Brasília International = Brasília
CNF -19.634 -43.969 12 Belo Horizonte/Confins International = Belo Horizonte
SSA -12.911 -38.331 7.5 Salvador International = Salvador
REC -8.126 -34.923 9.5 Recife/Guararapes International = Recife; Olinda
FOR -3.776 -38.533 5.5 Fortaleza International = Fortaleza
NAT -5.768 -35.376 2.3 Natal International = Natal
POA -29.994 -51.171 7 Porto Alegre/Salgado Filho International = Porto Alegre
CWB -25.528 -49.176 5.8 Afonso Pena International = Curitiba
FLN -27.670 -48.552 4.5 Florianópolis International = Florianópolis
MAO -3.039 -60.050 2.8 Manaus/Eduardo Gomes International = Manaus
BEL -1.379 -48.476 3.9 Belém/Val-de-Cans International = Belém
IGU -25.596 -54.487 1.9 Foz do Iguaçu International = Foz do Iguaçu
""",
    "AR": """
EZE -34.822 -58.536 11 Ministro Pistarini International = Ezeiza; Buenos Aires
AEP -34.559 -58.416 15 Jorge Newbery Airfield = Buenos Aires
COR -31.324 -64.208 2.7 Ingeniero Ambrosio Taravella International = Córdoba
MDZ -32.832 -68.793 2.4 Mendoza International = Mendoza
BRC -41.151 -71.158 2 San Carlos de Bariloche = San Carlos de Bariloche; Bariloche
USH -54.843 -68.296 1 Ushuaia International = Ushuaia
""",
    "CL": """
SCL -33.393 -70.786 25 Arturo Merino Benítez International = Santiago
""",
    "PE": """
LIM -12.022 -77.114 24 Jorge Chávez International = Lima; Callao
CUZ -13.536 -71.939 3.5 Alejandro Velasco Astete International = Cusco
""",
    "CO": """
BOG 4.702 -74.147 45 El Dorado International = Bogotá
MDE 6.165 -75.423 12 José María Córdova International = Medellín; Rionegro
CTG 10.442 -75.513 7 Rafael Núñez International = Cartagena
CLO 3.543 -76.382 7 Alfonso Bonilla Aragón International = Cali; Palmira
""",
    "EC": """
UIO -0.129 -78.358 5.5 Mariscal Sucre International = Quito
GYE -2.157 -79.884 4.5 José Joaquín de Olmedo International = Guayaquil
""",
    "VE": """
CCS 10.603 -66.991 4 Simón Bolívar International = Caracas; Maiquetía
""",
    "BO": """
VVI -17.645 -63.135 3 Viru Viru International = Santa Cruz de la Sierra
LPB -16.513 -68.192 2 El Alto International = La Paz; El Alto
""",
    "PY": """
ASU -25.240 -57.520 1.2 Silvio Pettirossi International = Asunción
""",
    "UY": """
MVD -34.838 -56.031 2.2 Carrasco International = Montevideo
""",
    "GY": """
GEO 6.499 -58.254 0.7 Cheddi Jagan International = Georgetown
""",
    "SR": """
PBM 5.453 -55.188 0.5 Johan Adolf Pengel International = Paramaribo
""",
    "GB": """
LHR 51.470 -0.455 84 London Heathrow = London; Windsor
LGW 51.148 -0.190 43 London Gatwick = Crawley; London
STN 51.885 0.235 29 London Stansted = Bishop's Stortford; London
LTN 51.875 -0.368 17 London Luton = Luton; London
LCY 51.505 0.055 3.5 London City = London
SEN 51.571 0.696 0.2 London Southend = Southend-on-Sea; Southend
MAN 53.354 -2.275 31 Manchester = Manchester; Stockport; Salford
BHX 52.454 -1.748 13 Birmingham = Birmingham; Solihull; Wolverhampton
EDI 55.950 -3.373 16 Edinburgh = Edinburgh
GLA 55.872 -4.433 8 Glasgow = Glasgow; Paisley
PIK 55.509 -4.587 0.5 Glasgow Prestwick = Prestwick; Ayr
BRS 51.383 -2.719 10.6 Bristol = Bristol; Bath
LPL 53.334 -2.850 5 Liverpool John Lennon = Liverpool
NCL 55.038 -1.692 5.2 Newcastle International = Newcastle upon Tyne; Newcastle; Gateshead; Sunderland
LBA 53.866 -1.661 4.2 Leeds Bradford = Leeds; Bradford
EMA 52.831 -1.328 4.2 East Midlands = Nottingham; Derby; Leicester
BFS 54.658 -6.216 6.8 Belfast International = Belfast; Antrim
BHD 54.618 -5.873 2.4 George Best Belfast City = Belfast
CWL 51.397 -3.343 0.9 Cardiff = Cardiff; Barry
ABZ 57.202 -2.198 2.3 Aberdeen International = Aberdeen
INV 57.543 -4.048 0.8 Inverness = Inverness
EXT 50.734 -3.414 0.45 Exeter = Exeter
SOU 50.950 -1.357 0.9 Southampton = Southampton; Winchester
BOH 50.780 -1.843 1 Bournemouth = Bournemouth; Poole
NWI 52.676 1.283 0.35 Norwich = Norwich
""",
    "JE": """
JER 49.208 -2.195 1.6 Jersey = Saint Helier; Jersey
""",
    "GG": """
GCI 49.435 -2.602 0.8 Guernsey = Saint Peter Port; Guernsey
""",
    "IM": """
IOM 54.083 -4.624 0.6 Isle of Man = Douglas; Castletown; Isle of Man
""",
    "IE": """
DUB 53.421 -6.270 34 Dublin = Dublin
ORK 51.841 -8.491 3 Cork = Cork
SNN 52.702 -8.925 2 Shannon = Shannon; Limerick; Ennis
NOC 53.910 -8.819 0.8 Ireland West Knock = Knock
""",
    "FR": """
CDG 49.013 2.550 70 Paris Charles de Gaulle = Paris
ORY 48.723 2.379 33 Paris Orly = Paris; Orly; Versailles
BVA 49.454 2.113 6 Paris Beauvais = Beauvais
BSL 47.590 7.529 8.5 EuroAirport Basel Mulhouse Freiburg = Saint-Louis; Basel; Mulhouse; Freiburg im Breisgau; Freiburg
NCE 43.658 7.216 14 Nice Côte d'Azur = Nice; Monaco; Antibes
LYS 45.726 5.081 10 Lyon-Saint Exupéry = Lyon
MRS 43.439 5.221 11 Marseille Provence = Marseille; Aix-en-Provence
TLS 43.629 1.364 7.8 Toulouse-Blagnac = Toulouse
BOD 44.828 -0.716 6.6 Bordeaux-Mérignac = Bordeaux
NTE 47.153 -1.611 6.6 Nantes Atlantique = Nantes
MPL 43.576 3.963 1.9 Montpellier-Méditerranée = Montpellier
LIL 50.562 3.089 1.9 Lille = Lille
SXB 48.538 7.628 1.1 Strasbourg = Strasbourg
BIA 42.553 9.484 1.6 Bastia-Poretta = Bastia
AJA 41.924 8.803 1.6 Ajaccio Napoleon Bonaparte = Ajaccio
""",
    "DE": """
FRA 50.034 8.570 61 Frankfurt = Frankfurt am Main; Frankfurt; Mainz; Wiesbaden; Darmstadt
MUC 48.354 11.786 41 Munich = Munich; Freising
BER 52.366 13.503 25 Berlin Brandenburg = Berlin; Potsdam; Schönefeld
DUS 51.289 6.767 20 Düsseldorf = Düsseldorf; Duisburg; Krefeld
HAM 53.630 9.988 14.5 Hamburg = Hamburg
CGN 50.866 7.143 10 Cologne Bonn = Cologne; Bonn
STR 48.690 9.222 9 Stuttgart = Stuttgart
HAJ 52.461 9.685 5 Hannover = Hannover; Hanover
NUE 49.499 11.078 4 Nuremberg = Nuremberg; Fürth; Erlangen
DTM 51.518 7.612 3 Dortmund = Dortmund
LEJ 51.424 12.236 2.2 Leipzig/Halle = Leipzig; Halle
BRE 53.047 8.787 1.8 Bremen = Bremen
FKB 48.779 8.081 1.8 Karlsruhe/Baden-Baden = Karlsruhe; Baden-Baden
DRS 51.133 13.767 1 Dresden = Dresden
""",
    "CH": """
ZRH 47.458 8.548 31 Zurich = Zürich; Winterthur
GVA 46.238 6.109 17.8 Geneva = Geneva
""",
    "AT": """
VIE 48.110 16.570 31 Vienna International = Vienna
SZG 47.793 13.004 1.8 Salzburg = Salzburg
INN 47.260 11.344 0.9 Innsbruck = Innsbruck
GRZ 46.991 15.440 0.75 Graz = Graz
""",
    "NL": """
AMS 52.310 4.768 66 Amsterdam Schiphol = Amsterdam; Haarlem; Leiden; Utrecht
EIN 51.450 5.375 6.8 Eindhoven = Eindhoven
RTM 51.957 4.437 2.2 Rotterdam The Hague = Rotterdam; The Hague; Delft
""",
    "BE": """
BRU 50.901 4.484 23.6 Brussels = Brussels; Leuven; Mechelen
CRL 50.460 4.453 10 Brussels South Charleroi = Charleroi
""",
    "LU": """
LUX 49.627 6.211 5 Luxembourg = Luxembourg
""",
    "DK": """
CPH 55.618 12.656 30 Copenhagen = Copenhagen
BLL 55.740 9.152 4 Billund = Billund
AAL 57.093 9.849 1.5 Aalborg = Aalborg
AAR 56.300 10.619 0.5 Aarhus = Aarhus
""",
    "NO": """
OSL 60.194 11.100 26 Oslo Gardermoen = Oslo
BGO 60.293 5.218 6.7 Bergen Flesland = Bergen
TRD 63.458 10.924 4.3 Trondheim Værnes = Trondheim
SVG 58.877 5.638 4.2 Stavanger Sola = Stavanger; Sandnes
TOS 69.683 18.919 2.6 Tromsø = Tromsø
BOO 67.269 14.365 1.8 Bodø = Bodø
""",
    "SE": """
ARN 59.652 17.919 22.5 Stockholm Arlanda = Stockholm; Uppsala
BMA 59.354 17.942 1 Stockholm Bromma = Stockholm
GOT 57.663 12.280 5.7 Göteborg Landvetter = Göteborg; Gothenburg
MMX 55.536 13.376 1.8 Malmö = Malmö; Lund
""",
    "FI": """
HEL 60.317 24.963 16.5 Helsinki-Vantaa = Helsinki; Vantaa; Espoo
OUL 64.930 25.355 0.9 Oulu = Oulu
RVN 66.565 25.830 1 Rovaniemi = Rovaniemi
""",
    "IS": """
KEF 63.985 -22.606 8 Keflavík International = Keflavík; Reykjavik
RKV 64.130 -21.941 0.3 Reykjavik Domestic = Reykjavik
""",
    "ES": """
MAD 40.472 -3.561 66 Adolfo Suárez Madrid-Barajas = Madrid
BCN 41.297 2.078 55 Barcelona-El Prat = Barcelona; Sitges
PMI 39.552 2.739 33 Palma de Mallorca = Palma; Palma de Mallorca; Mallorca; Majorca
AGP 36.675 -4.499 25 Málaga-Costa del Sol = Málaga; Marbella; Torremolinos; Fuengirola
ALC 38.282 -0.558 18 Alicante-Elche = Alicante; Elche; Benidorm
VLC 39.489 -0.482 10.8 Valencia = Valencia
SVQ 37.418 -5.893 9 Seville = Seville
BIO 43.301 -2.911 6.8 Bilbao = Bilbao
SCQ 42.896 -8.415 3.6 Santiago-Rosalía de Castro = Santiago de Compostela
GRO 41.901 2.761 1.6 Girona-Costa Brava = Girona
GRX 37.189 -3.777 1 Granada = Granada
IBZ 38.873 1.373 9 Ibiza = Ibiza
MAH 39.863 4.219 4 Menorca = Mahón; Maó; Menorca; Minorca
LPA 27.932 -15.387 15 Gran Canaria = Las Palmas de Gran Canaria; Las Palmas; Gran Canaria
TFS 28.044 -16.572 13.7 Tenerife South = Adeje; Los Cristianos; Tenerife
TFN 28.483 -16.342 6.7 Tenerife North = Santa Cruz de Tenerife; San Cristóbal de La Laguna; Tenerife
ACE 28.946 -13.605 8.7 Lanzarote = Arrecife; Lanzarote
FUE 28.453 -13.864 6.4 Fuerteventura = Puerto del Rosario; Fuerteventura
""",
    "PT": """
LIS 38.774 -9.134 35 Lisbon Humberto Delgado = Lisbon; Sintra
OPO 41.248 -8.681 15.5 Porto Francisco Sá Carneiro = Porto
FAO 37.014 -7.966 9.8 Faro = Faro; Albufeira; Algarve
FNC 32.698 -16.775 5 Madeira Cristiano Ronaldo International = Funchal; Madeira
PDL 37.741 -25.698 2.5 Ponta Delgada João Paulo II = Ponta Delgada
""",
    "IT": """
FCO 41.800 12.239 49 Rome Fiumicino Leonardo da Vinci = Rome; Fiumicino
CIA 41.799 12.595 3.9 Rome Ciampino = Rome; Ciampino
MXP 45.631 8.728 29 Milan Malpensa = Milan
LIN 45.445 9.277 10.6 Milan Linate = Milan
BGY 45.669 9.704 17 Milan Bergamo Orio al Serio = Bergamo; Milan
VCE 45.505 12.352 11.5 Venice Marco Polo = Venice; Mestre; Padua
TSF 45.648 12.194 3 Treviso = Treviso
NAP 40.886 14.291 12.6 Naples International = Naples; Sorrento
BLQ 44.535 11.289 10.8 Bologna Guglielmo Marconi = Bologna; Modena
FLR 43.810 11.205 3.5 Florence = Florence
PSA 43.684 10.393 5.5 Pisa International = Pisa; Livorno; Lucca
TRN 45.201 7.650 4.7 Turin = Turin
GOA 44.413 8.838 1.3 Genoa Cristoforo Colombo = Genoa
VRN 45.396 10.888 3.7 Verona Villafranca = Verona
CTA 37.467 15.066 12 Catania-Fontanarossa = Catania; Taormina; Syracuse
PMO 38.176 13.091 8.9 Palermo Falcone Borsellino = Palermo
CAG 39.251 9.054 5 Cagliari Elmas = Cagliari
OLB 40.899 9.518 3.9 Olbia Costa Smeralda = Olbia
BRI 41.139 16.761 7.3 Bari Karol Wojtyła = Bari
BDS 40.658 17.947 3.4 Brindisi = Brindisi; Lecce
""",
    "MT": """
MLA 35.858 14.478 9 Malta International = Valletta; Malta; Sliema
""",
    "GR": """
ATH 37.936 23.945 32 Athens International = Athens; Piraeus
SKG 40.520 22.971 7.4 Thessaloniki = Thessaloniki
HER 35.340 25.180 8.7 Heraklion = Heraklion; Crete
CHQ 35.532 24.150 4 Chania = Chania
RHO 36.405 28.086 7 Rhodes = Rhodes
CFU 39.602 19.912 4.4 Corfu = Corfu
JTR 36.399 25.479 2.9 Santorini = Thira; Fira; Santorini; Oia
JMK 37.435 25.348 1.6 Mykonos = Mykonos
KGS 36.793 27.092 2.9 Kos = Kos
ZTH 37.751 20.884 2.2 Zakynthos = Zakynthos
""",
    "CY": """
LCA 34.875 33.625 8.6 Larnaca International = Larnaca; Nicosia; Limassol
PFO 34.718 32.486 3.6 Paphos International = Paphos
""",
    "TR": """
IST 41.275 28.752 80 Istanbul = Istanbul
SAW 40.899 29.309 41 Sabiha Gökçen International = Istanbul; Pendik
ESB 40.128 32.995 12.9 Ankara Esenboğa = Ankara
AYT 36.899 30.801 38 Antalya = Antalya; Belek; Side
ADB 38.292 27.157 11.5 İzmir Adnan Menderes = İzmir
DLM 36.713 28.793 5.6 Dalaman = Dalaman; Marmaris; Fethiye
BJV 37.251 27.664 4.3 Milas-Bodrum = Bodrum; Milas
""",
    "CZ": """
PRG 50.101 14.260 16 Prague Václav Havel = Prague
BRQ 49.151 16.694 0.7 Brno-Tuřany = Brno
""",
    "SK": """
BTS 48.170 17.213 1.9 Bratislava = Bratislava
KSC 48.663 21.241 0.7 Košice International = Košice
""",
    "HU": """
BUD 47.437 19.256 17.6 Budapest Ferenc Liszt International = Budapest
""",
    "PL": """
WAW 52.166 20.967 21 Warsaw Chopin = Warsaw
WMI 52.451 20.652 2.8 Warsaw Modlin = Warsaw; Nowy Dwór Mazowiecki
KRK 50.078 19.785 11 Kraków John Paul II International = Kraków
GDN 54.378 18.466 6.7 Gdańsk Lech Wałęsa = Gdańsk; Gdynia; Sopot
KTW 50.474 19.080 6.4 Katowice = Katowice
WRO 51.103 16.886 4.5 Wrocław = Wrocław
POZ 52.421 16.826 3.6 Poznań-Ławica = Poznań
""",
    "SI": """
LJU 46.224 14.458 1.4 Ljubljana Jože Pučnik = Ljubljana; Bled
""",
    "HR": """
ZAG 45.743 16.069 4.3 Zagreb Franjo Tuđman = Zagreb
SPU 43.539 16.298 3.6 Split = Split; Trogir
DBV 42.561 18.268 2.9 Dubrovnik = Dubrovnik
ZAD 44.108 15.347 1.5 Zadar = Zadar
PUY 44.894 13.922 0.4 Pula = Pula; Rovinj
""",
    "BA": """
SJJ 43.825 18.331 1.8 Sarajevo International = Sarajevo
""",
    "RS": """
BEG 44.818 20.309 8.4 Belgrade Nikola Tesla = Belgrade
""",
    "ME": """
TGD 42.359 19.252 1.9 Podgorica = Podgorica
TIV 42.405 18.723 0.9 Tivat = Tivat; Kotor; Budva
""",
    "XK": """
PRN 42.573 21.036 4 Pristina International = Pristina
""",
    "MK": """
SKP 41.962 21.621 3.1 Skopje International = Skopje
""",
    "AL": """
TIA 41.415 19.721 10.7 Tirana International = Tirana; Durrës
""",
    "BG": """
SOF 42.697 23.414 8 Sofia = Sofia
VAR 43.232 27.825 1.5 Varna = Varna
BOJ 42.570 27.515 1.9 Burgas = Burgas
""",
    "RO": """
OTP 44.571 26.085 16 Bucharest Henri Coandă International = Bucharest
CLJ 46.785 23.686 3.3 Cluj Avram Iancu International = Cluj-Napoca
IAS 47.179 27.621 2.3 Iași International = Iași
TSR 45.810 21.338 1.2 Timișoara Traian Vuia International = Timișoara
""",
    "MD": """
RMO 46.928 28.931 4 Chișinău International = Chisinau
""",
    "UA": """
KBP 50.345 30.895 10 Kyiv Boryspil International = Kyiv; Boryspil
LWO 49.813 23.956 2 Lviv Danylo Halytskyi International = Lviv
ODS 46.427 30.676 1.5 Odesa International = Odesa; Odessa
""",
    "BY": """
MSQ 53.882 28.031 3 Minsk National = Minsk
""",
    "LT": """
VNO 54.634 25.286 4.8 Vilnius = Vilnius
KUN 54.964 24.085 1.4 Kaunas = Kaunas
""",
    "LV": """
RIX 56.924 23.971 7 Riga International = Riga; Jūrmala
""",
    "EE": """
TLL 59.413 24.833 3.4 Tallinn = Tallinn
""",
    "RU": """
SVO 55.973 37.415 43 Moscow Sheremetyevo = Moscow; Khimki
DME 55.409 37.906 15 Moscow Domodedovo = Domodedovo; Moscow
VKO 55.592 37.262 16 Moscow Vnukovo = Moscow
LED 59.800 30.263 20 Pulkovo = Saint Petersburg
AER 43.450 39.957 13 Sochi International = Sochi; Adler
KZN 55.606 49.279 5 Kazan International = Kazan
SVX 56.743 60.803 8 Koltsovo International = Yekaterinburg
OVB 55.013 82.651 9 Tolmachevo = Novosibirsk
VVO 43.399 132.148 2.8 Vladivostok International = Vladivostok
""",
    "GE": """
TBS 41.669 44.955 4.7 Tbilisi International = Tbilisi
""",
    "AM": """
EVN 40.147 44.396 5.2 Zvartnots International = Yerevan
""",
    "AZ": """
GYD 40.468 50.047 7 Heydar Aliyev International = Baku
""",
    "KZ": """
ALA 43.352 77.041 11 Almaty International = Almaty
NQZ 51.022 71.467 8 Nursultan Nazarbayev International = Astana
""",
    "UZ": """
TAS 41.258 69.281 8.7 Tashkent International = Tashkent
SKD 39.701 66.984 1 Samarkand International = Samarkand
""",
    "KG": """
FRU 43.061 74.478 4.5 Manas International = Bishkek
""",
    "MN": """
UBN 47.647 106.820 2 Chinggis Khaan International = Ulaanbaatar; Ulan Bator
""",
    "AE": """
DXB 25.253 55.366 92 Dubai International = Dubai
DWC 24.896 55.161 1.1 Al Maktoum International = Jebel Ali; Dubai
AUH 24.433 54.651 29 Zayed International = Abu Dhabi
SHJ 25.329 55.517 17 Sharjah International = Sharjah; Ajman
""",
    "QA": """
DOH 25.273 51.608 52 Hamad International = Doha
""",
    "BH": """
BAH 26.271 50.634 9.4 Bahrain International = Manama; Muharraq
""",
    "KW": """
KWI 29.227 47.969 15.5 Kuwait International = Kuwait City
""",
    "OM": """
MCT 23.593 58.284 12.9 Muscat International = Muscat
SLL 17.039 54.091 1.6 Salalah International = Salalah
""",
    "SA": """
RUH 24.958 46.699 37 King Khalid International = Riyadh
JED 21.680 39.157 49 King Abdulaziz International = Jeddah; Mecca
MED 24.553 39.705 10 Prince Mohammad bin Abdulaziz International = Medina
DMM 26.471 49.798 12.8 King Fahd International = Dammam; Khobar; Al Khobar; Dhahran
""",
    "JO": """
AMM 31.723 35.993 8.8 Queen Alia International = Amman
""",
    "LB": """
BEY 33.821 35.488 5.6 Beirut-Rafic Hariri International = Beirut
""",
    "IL": """
TLV 32.011 34.887 14 Ben Gurion = Tel Aviv; Jerusalem; Lod
ETM 29.724 35.011 0.5 Ramon = Eilat
""",
    "SY": """
DAM 33.411 36.516 1 Damascus International = Damascus
""",
    "IQ": """
BGW 33.263 44.235 3 Baghdad International = Baghdad
EBL 36.238 43.963 2 Erbil International = Erbil
""",
    "IR": """
IKA 35.416 51.152 7 Tehran Imam Khomeini International = Tehran
THR 35.689 51.313 13 Mehrabad International = Tehran
""",
    "EG": """
CAI 30.122 31.406 28 Cairo International = Cairo; Giza
HRG 27.178 33.799 9 Hurghada International = Hurghada
SSH 27.977 34.395 7 Sharm El Sheikh International = Sharm el-Sheikh
LXR 25.671 32.707 1 Luxor International = Luxor
ASW 23.964 32.820 0.6 Aswan International = Aswan
HBE 30.918 29.696 1.5 Borg El Arab International = Alexandria
""",
    "MA": """
CMN 33.367 -7.590 10 Mohammed V International = Casablanca
RAK 31.607 -8.036 9 Marrakesh Menara = Marrakesh; Marrakech
AGA 30.325 -9.413 3 Agadir-Al Massira = Agadir
TNG 35.727 -5.917 2.4 Tangier Ibn Battouta = Tangier
FEZ 33.927 -4.978 1.8 Fès-Saïs = Fes
RBA 34.051 -6.752 1.5 Rabat-Salé = Rabat; Salé
""",
    "DZ": """
ALG 36.691 3.215 8 Houari Boumediene = Algiers
""",
    "TN": """
TUN 36.851 10.227 7 Tunis-Carthage International = Tunis
""",
    "SN": """
DSS 14.670 -17.073 2.9 Blaise Diagne International = Dakar
""",
    "CI": """
ABJ 5.261 -3.926 2.4 Félix-Houphouët-Boigny International = Abidjan
""",
    "GH": """
ACC 5.605 -0.167 3.4 Kotoka International = Accra
""",
    "NG": """
LOS 6.577 3.321 6.5 Murtala Muhammed International = Lagos
ABV 9.007 7.263 6 Nnamdi Azikiwe International = Abuja
""",
    "CM": """
DLA 4.006 9.719 1.5 Douala International = Douala
""",
    "CD": """
FIH -4.386 15.445 1 N'djili International = Kinshasa
""",
    "ET": """
ADD 8.978 38.799 13 Addis Ababa Bole International = Addis Ababa
""",
    "KE": """
NBO -1.319 36.928 8 Jomo Kenyatta International = Nairobi
MBA -4.035 39.594 1.5 Moi International = Mombasa
""",
    "UG": """
EBB 0.042 32.443 2 Entebbe International = Entebbe; Kampala
""",
    "RW": """
KGL -1.969 30.140 1 Kigali International = Kigali
""",
    "TZ": """
DAR -6.878 39.203 2.8 Julius Nyerere International = Dar es Salaam
JRO -3.429 37.074 1 Kilimanjaro International = Arusha; Moshi
ZNZ -6.222 39.225 2 Abeid Amani Karume International = Zanzibar
""",
    "ZA": """
JNB -26.139 28.246 19 O. R. Tambo International = Johannesburg; Kempton Park
CPT -33.965 18.602 10 Cape Town International = Cape Town; Stellenbosch
DUR -29.614 31.120 5 King Shaka International = Durban
PLZ -33.985 25.617 1.4 Chief Dawid Stuurman International = Gqeberha; Port Elizabeth
""",
    "NA": """
WDH -22.480 17.471 0.9 Hosea Kutako International = Windhoek
""",
    "BW": """
GBE -24.555 25.918 0.5 Sir Seretse Khama International = Gaborone
""",
    "ZW": """
HRE -17.932 31.093 1.3 Robert Gabriel Mugabe International = Harare
VFA -18.096 25.839 0.4 Victoria Falls = Victoria Falls
""",
    "ZM": """
LUN -15.331 28.453 1.5 Kenneth Kaunda International = Lusaka
""",
    "MZ": """
MPM -25.921 32.573 1 Maputo International = Maputo
""",
    "MU": """
MRU -20.430 57.684 4 Sir Seewoosagur Ramgoolam International = Port Louis; Mahébourg
""",
    "RE": """
RUN -20.887 55.510 2.6 Roland Garros = Saint-Denis
""",
    "SC": """
SEZ -4.674 55.522 1.3 Seychelles International = Victoria
""",
    "MG": """
TNR -18.797 47.479 1 Ivato International = Antananarivo
""",
    "JP": """
HND 35.552 139.780 86 Tokyo Haneda = Tokyo; Yokohama; Kawasaki
NRT 35.772 140.393 40 Narita International = Narita; Tokyo; Chiba
KIX 34.432 135.230 31 Kansai International = Osaka; Kyoto; Kobe; Sakai; Nara
ITM 34.785 135.438 15 Osaka Itami = Itami; Osaka; Kyoto
UKB 34.633 135.224 3.5 Kobe = Kobe
NGO 34.858 136.805 11 Chubu Centrair International = Nagoya
CTS 42.775 141.692 24 New Chitose = Chitose; Sapporo
FUK 33.586 130.451 26 Fukuoka = Fukuoka
OKA 26.196 127.646 22 Naha = Naha; Okinawa
KOJ 31.803 130.719 5.5 Kagoshima = Kagoshima
SDJ 38.140 140.917 3.6 Sendai = Sendai
KMJ 32.837 130.855 3.5 Kumamoto = Kumamoto
NGS 32.917 129.914 3 Nagasaki = Nagasaki
HIJ 34.436 132.919 2.6 Hiroshima = Hiroshima
KMQ 36.395 136.407 1.8 Komatsu = Komatsu; Kanazawa
""",
    "KR": """
ICN 37.460 126.441 71 Incheon International = Incheon; Seoul
GMP 37.558 126.791 23 Gimpo International = Seoul; Gimpo
PUS 35.180 128.938 15 Gimhae International = Busan; Gimhae
CJU 33.511 126.493 29 Jeju International = Jeju City; Jeju
""",
    "CN": """
PEK 40.073 116.598 67 Beijing Capital International = Beijing
PKX 39.509 116.411 49 Beijing Daxing International = Beijing
PVG 31.143 121.805 77 Shanghai Pudong International = Shanghai
SHA 31.198 121.336 48 Shanghai Hongqiao International = Shanghai
CAN 23.392 113.299 76 Guangzhou Baiyun International = Guangzhou
SZX 22.639 113.811 61 Shenzhen Bao'an International = Shenzhen
CTU 30.579 103.947 30 Chengdu Shuangliu International = Chengdu
TFU 30.313 104.441 55 Chengdu Tianfu International = Chengdu
CKG 29.719 106.642 48 Chongqing Jiangbei International = Chongqing
XIY 34.447 108.752 47 Xi'an Xianyang International = Xi'an; Xianyang
KMG 25.102 102.929 47 Kunming Changshui International = Kunming
HGH 30.230 120.434 48 Hangzhou Xiaoshan International = Hangzhou
NKG 31.742 118.862 31 Nanjing Lukou International = Nanjing
WUH 30.784 114.208 31 Wuhan Tianhe International = Wuhan
CSX 28.189 113.220 31 Changsha Huanghua International = Changsha
XMN 24.544 118.128 28 Xiamen Gaoqi International = Xiamen
TAO 36.362 120.088 26 Qingdao Jiaodong International = Qingdao
TSN 39.124 117.346 20 Tianjin Binhai International = Tianjin
HRB 45.623 126.250 24 Harbin Taiping International = Harbin
SHE 41.640 123.483 24 Shenyang Taoxian International = Shenyang
DLC 38.966 121.539 19 Dalian Zhoushuizi International = Dalian
CGO 34.520 113.841 28 Zhengzhou Xinzheng International = Zhengzhou
HAK 19.935 110.459 26 Haikou Meilan International = Haikou
SYX 18.303 109.412 21 Sanya Phoenix International = Sanya
KWL 25.218 110.039 6 Guilin Liangjiang International = Guilin
URC 43.907 87.474 27 Ürümqi Tianshan International = Ürümqi
""",
    "HK": """
HKG 22.308 113.918 53 Hong Kong International = Hong Kong; Kowloon
""",
    "MO": """
MFM 22.150 113.592 7.6 Macau International = Macau
""",
    "TW": """
TPE 25.078 121.233 45 Taiwan Taoyuan International = Taoyuan; Taoyuan City; Taipei; New Taipei
TSA 25.069 121.552 5 Taipei Songshan = Taipei
KHH 22.577 120.350 6 Kaohsiung International = Kaohsiung
RMQ 24.265 120.621 2 Taichung International = Taichung
""",
    "SG": """
SIN 1.359 103.989 68 Singapore Changi = Singapore
""",
    "MY": """
KUL 2.746 101.710 57 Kuala Lumpur International = Kuala Lumpur; Putrajaya
PEN 5.297 100.277 7.5 Penang International = George Town; Penang
JHB 1.641 103.670 4 Senai International = Johor Bahru
BKI 5.937 116.051 8 Kota Kinabalu International = Kota Kinabalu
KCH 1.485 110.347 5 Kuching International = Kuching
LGK 6.330 99.729 2.9 Langkawi International = Langkawi
""",
    "TH": """
BKK 13.681 100.747 62 Bangkok Suvarnabhumi = Bangkok
DMK 13.913 100.607 30 Don Mueang International = Bangkok
HKT 8.113 98.317 17 Phuket International = Phuket; Patong
CNX 18.767 98.963 9 Chiang Mai International = Chiang Mai
KBV 8.099 98.986 2.8 Krabi International = Krabi; Ao Nang
USM 9.548 100.062 2.8 Samui = Ko Samui; Koh Samui
UTP 12.680 101.005 0.5 U-Tapao International = Pattaya; Rayong
""",
    "VN": """
SGN 10.819 106.652 40 Tan Son Nhat International = Ho Chi Minh City
HAN 21.221 105.807 29 Noi Bai International = Hanoi
DAD 16.044 108.199 13 Da Nang International = Da Nang; Hoi An
CXR 11.998 109.219 6.6 Cam Ranh International = Nha Trang; Cam Ranh
PQC 10.170 103.993 4 Phu Quoc International = Phu Quoc
""",
    "LA": """
VTE 17.988 102.563 2 Wattay International = Vientiane
LPQ 19.897 102.161 0.7 Luang Prabang International = Luang Prabang
""",
    "KH": """
SAI 13.370 104.224 1.5 Siem Reap-Angkor International = Siem Reap
""",
    "MM": """
RGN 16.907 96.133 4 Yangon International = Yangon
""",
    "PH": """
MNL 14.509 121.020 50 Ninoy Aquino International = Manila; Quezon City; Makati; Pasay
CRK 15.186 120.560 2.4 Clark International = Angeles City; Angeles; Mabalacat
CEB 10.307 123.979 11 Mactan-Cebu International = Cebu City; Cebu; Lapu-Lapu City
DVO 7.125 125.646 4 Francisco Bangoy International = Davao; Davao City
""",
    "ID": """
CGK -6.126 106.656 55 Soekarno-Hatta International = Jakarta; Tangerang
HLP -6.267 106.891 4 Halim Perdanakusuma International = Jakarta
DPS -8.748 115.167 24 Ngurah Rai International = Denpasar; Bali; Kuta; Ubud; Seminyak
SUB -7.380 112.787 14 Juanda International = Surabaya
YIA -7.900 110.057 4 Yogyakarta International = Yogyakarta
KNO 3.642 98.885 7 Kualanamu International = Medan
UPG -5.062 119.554 9 Sultan Hasanuddin International = Makassar
LOP -8.757 116.277 2.5 Lombok International = Mataram; Lombok
""",
    "BN": """
BWN 4.944 114.928 1.5 Brunei International = Bandar Seri Begawan
""",
    "IN": """
DEL 28.566 77.103 77 Indira Gandhi International = New Delhi; Delhi; Gurgaon; Gurugram; Noida
BOM 19.089 72.868 55 Chhatrapati Shivaji Maharaj International = Mumbai; Thane
BLR 13.198 77.706 41 Kempegowda International = Bengaluru; Bangalore
HYD 17.240 78.429 27 Rajiv Gandhi International = Hyderabad; Secunderabad
MAA 12.990 80.169 22 Chennai International = Chennai
CCU 22.654 88.447 21 Netaji Subhas Chandra Bose International = Kolkata
AMD 23.077 72.634 13 Sardar Vallabhbhai Patel International = Ahmedabad; Gandhinagar
COK 10.152 76.402 11 Cochin International = Kochi; Cochin; Ernakulam
PNQ 18.582 73.920 10 Pune = Pune
GOI 15.381 73.831 7 Goa Dabolim = Goa; Vasco da Gama; Margao; Panaji; Panjim
GOX 15.733 73.863 4.6 Goa Manohar International = Goa; Mapusa; Panaji
TRV 8.482 76.920 4.9 Thiruvananthapuram International = Thiruvananthapuram; Trivandrum
JAI 26.824 75.812 6 Jaipur International = Jaipur
LKO 26.761 80.889 6 Lucknow International = Lucknow
GAU 26.106 91.586 6 Guwahati International = Guwahati
SXR 33.987 74.774 4.5 Srinagar International = Srinagar
IXC 30.674 76.789 4 Chandigarh International = Chandigarh
ATQ 31.710 74.797 3.5 Amritsar International = Amritsar
VNS 25.452 82.859 3.5 Varanasi International = Varanasi
""",
    "NP": """
KTM 27.697 85.359 8.6 Tribhuvan International = Kathmandu; Patan
""",
    "BT": """
PBH 27.403 89.426 0.3 Paro International = Paro; Thimphu
""",
    "BD": """
DAC 23.843 90.398 11 Hazrat Shahjalal International = Dhaka
CGP 22.250 91.813 1.6 Shah Amanat International = Chattogram; Chittagong
""",
    "LK": """
CMB 7.181 79.884 8.8 Bandaranaike International = Colombo; Negombo
""",
    "MV": """
MLE 4.192 73.529 4 Velana International = Malé
""",
    "PK": """
KHI 24.907 67.161 7 Jinnah International = Karachi
LHE 31.522 74.404 5.6 Allama Iqbal International = Lahore
ISB 33.549 72.826 6 Islamabad International = Islamabad; Rawalpindi
PEW 33.994 71.515 1.5 Bacha Khan International = Peshawar
""",
    "AF": """
KBL 34.566 69.212 1 Kabul International = Kabul
""",
    "AU": """
SYD -33.946 151.177 42 Sydney Kingsford Smith = Sydney; Parramatta
MEL -37.673 144.843 35 Melbourne Tullamarine = Melbourne
AVV -38.039 144.469 1 Avalon = Geelong; Melbourne
BNE -27.384 153.118 23 Brisbane = Brisbane
OOL -28.164 153.505 6.3 Gold Coast = Gold Coast; Coolangatta; Byron Bay
MCY -26.603 153.091 1.8 Sunshine Coast = Maroochydore; Sunshine Coast; Noosa Heads; Noosa
PER -31.940 115.967 16 Perth = Perth; Fremantle
ADL -34.945 138.531 8.6 Adelaide = Adelaide
CBR -35.307 149.195 3 Canberra = Canberra
HBA -42.836 147.510 2.8 Hobart = Hobart
LST -41.545 147.214 1.4 Launceston = Launceston
CNS -16.886 145.755 4.9 Cairns = Cairns; Port Douglas
TSV -19.253 146.765 1.6 Townsville = Townsville
DRW -12.415 130.877 2 Darwin International = Darwin
ASP -23.807 133.902 0.5 Alice Springs = Alice Springs
AYQ -25.186 130.976 0.3 Ayers Rock = Yulara; Uluru
NTL -32.795 151.834 1.2 Newcastle = Newcastle
""",
    "NZ": """
AKL -37.008 174.792 18.6 Auckland = Auckland
WLG -41.327 174.805 5.4 Wellington International = Wellington
CHC -43.489 172.532 6.2 Christchurch International = Christchurch
ZQN -45.021 168.739 2.5 Queenstown = Queenstown
DUD -45.928 170.198 0.9 Dunedin = Dunedin
NSN -41.298 173.221 0.8 Nelson = Nelson
ROT -38.109 176.317 0.2 Rotorua = Rotorua
""",
    "FJ": """
NAN -17.755 177.443 2.5 Nadi International = Nadi
SUV -18.043 178.559 0.3 Nausori International = Suva
""",
    "PF": """
PPT -17.553 -149.607 1.5 Faa'a International = Papeete; Tahiti
""",
    "NC": """
NOU -22.015 166.213 0.5 La Tontouta International = Nouméa
""",
    "WS": """
APW -13.830 -172.008 0.4 Faleolo International = Apia
""",
    "TO": """
TBU -21.241 -175.150 0.3 Fuaʻamotu International = Nuku'alofa
""",
    "VU": """
VLI -17.699 168.320 0.4 Bauerfield International = Port Vila
""",
    "PG": """
POM -9.443 147.220 1 Port Moresby Jacksons International = Port Moresby
""",
    "PW": """
ROR 7.367 134.544 0.1 Roman Tmetuchl International = Koror; Palau
""",
    "CK": """
RAR -21.203 -159.806 0.2 Rarotonga International = Avarua; Rarotonga
""",
}
# Other names people say for them. As a rule a name counts with the word "airport" behind it
# ("Logan Airport"). "*": also by itself, wherever the user is ("Heathrow"); "~": by itself only
# for people around there ("Midway" is a hundred towns to everybody else).
_ALSO = {
    "ATL": "Hartsfield*|Hartsfield-Jackson*|Hartsfield Atlanta",
    "DFW": "Dallas Fort Worth|Dallas/Ft. Worth",
    "DAL": "Love Field*",
    "ORD": "O'Hare*|OHare*",
    "MDW": "Midway~|Chicago Midway*",
    "LAX": "Tom Bradley",
    "BUR": "Bob Hope|Hollywood Burbank Bob Hope",
    "SNA": "John Wayne Orange County",
    "ONT": "Ontario International|Ontario California",
    "JFK": "Kennedy|John F. Kennedy*|JF Kennedy|J.F.K.*|Idlewild",
    "LGA": "LaGuardia*|La Guardia*",
    "EWR": "Newark Liberty*",
    "ISP": "MacArthur|Long Island MacArthur*",
    "SWF": "Stewart",
    "OAK": "Oakland International|San Francisco Bay Oakland",
    "SJC": "Mineta|Norman Y. Mineta San Jose|San Jose Mineta*",
    "SEA": "Sea-Tac*|SeaTac*|Sea Tac*",
    "LAS": "Harry Reid*|McCarran*",
    "CLT": "Charlotte Douglas*",
    "SFB": "Sanford Orlando",
    "FLL": "Fort Lauderdale Hollywood",
    "PHX": "Sky Harbor*|Phoenix Sky Harbor*",
    "AZA": "Mesa Gateway|Phoenix Mesa Gateway*",
    "IAH": "Bush Intercontinental*|George Bush|Bush|Houston Intercontinental|Intercontinental|Houston Bush",
    "HOU": "Hobby~|Houston Hobby*|William P. Hobby*|William Hobby",
    "BOS": "Logan~|Boston Logan*|General Edward Lawrence Logan",
    "MSP": "Minneapolis St Paul",
    "DTW": "Detroit Metro|Detroit Metropolitan|Metro Detroit|Detroit Wayne County",
    "BWI": "Thurgood Marshall|Baltimore Washington|BWI Marshall*|BWI Thurgood Marshall|"
           "Baltimore/Washington International Thurgood Marshall",
    "DCA": "Reagan~|Reagan National*|Ronald Reagan~|Washington National*|National|Reagan Washington National|Washington Reagan",
    "IAD": "Dulles*|Washington Dulles*",
    "SAN": "Lindbergh Field",
    "BNA": "Berry Field",
    "AUS": "Austin Bergstrom*|Bergstrom*",
    "HNL": "Daniel K. Inouye~|Daniel Inouye|Honolulu International",
    "KOA": "Kona International|Ellison Onizuka",
    "STL": "Lambert~|St. Louis Lambert*|Lambert-St. Louis*|Lambert Field",
    "RDU": "Raleigh Durham",
    "MSY": "Louis Armstrong|Armstrong|Louis Armstrong New Orleans*",
    "RSW": "Southwest Florida",
    "CLE": "Hopkins|Cleveland Hopkins*",
    "CVG": "Northern Kentucky|Cincinnati Northern Kentucky|Cincinnati/Northern Kentucky",
    "CMH": "John Glenn|John Glenn Columbus*|Port Columbus*",
    "MKE": "Mitchell|General Mitchell*|Milwaukee Mitchell*",
    "BDL": "Bradley|Bradley International*|Hartford Springfield",
    "ANC": "Ted Stevens|Ted Stevens Anchorage*",
    "ABQ": "Albuquerque Sunport*|Sunport~|Albuquerque International",
    "OMA": "Eppley*|Eppley Field*",
    "RNO": "Reno Tahoe",
    "SDF": "Muhammad Ali|Standiford Field|Louisville International",
    "OKC": "Will Rogers|Will Rogers World",
    "BUF": "Buffalo Niagara",
    "SYR": "Hancock|Syracuse Hancock*",
    "PVD": "T. F. Green*|TF Green*|Theodore Francis Green|Green",
    "MHT": "Manchester Boston~",
    "PWM": "Portland Jetport*|Portland International Jetport*",
    "GRR": "Gerald R. Ford|Gerald Ford",
    "FNT": "Bishop",
    "TVC": "Cherry Capital*",
    "CID": "Eastern Iowa",
    "MLI": "Quad City",
    "MSN": "Dane County",
    "ICT": "Eisenhower National|Dwight D. Eisenhower|Wichita Mid-Continent",
    "XNA": "Northwest Arkansas",
    "LIT": "Clinton National|Bill and Hillary Clinton|Adams Field",
    "DAY": "James M. Cox|Dayton International",
    "TOL": "Toledo Express*",
    "CAK": "Akron Canton",
    "LEX": "Blue Grass|Bluegrass",
    "TYS": "McGhee Tyson*",
    "BHM": "Shuttlesworth|Birmingham Shuttlesworth*",
    "VPS": "Destin-Fort Walton Beach|Eglin",
    "SRQ": "Sarasota Bradenton",
    "SAV": "Savannah Hilton Head",
    "CHS": "Charleston International",
    "GSP": "Greenville Spartanburg",
    "GSO": "Piedmont Triad|Piedmont",
    "ILM": "Wilmington International",
    "ROA": "Roanoke Blacksburg|Woodrum Field",
    "CRW": "Yeager~",
    "ABE": "Lehigh Valley International*",
    "AVP": "Wilkes-Barre Scranton",
    "TTN": "Trenton Mercer*",
    "HVN": "Tweed|Tweed-New Haven*",
    "EGE": "Eagle Vail|Vail Eagle|Eagle County",
    "BZN": "Gallatin Field|Bozeman Yellowstone",
    "BIL": "Logan International Billings|Billings Logan*",
    "FCA": "Glacier Park|Glacier International|Glacier Park International*",
    "MFR": "Rogue Valley|Rogue Valley International*",
    "RDM": "Roberts Field|Redmond Municipal",
    "FAT": "Fresno Yosemite",
    "BFL": "Meadows Field*",
    "STS": "Charles M. Schulz|Sonoma County",
    "SJU": "Luis Munoz Marin~|Munoz Marin",
    "GUM": "Guam International|A.B. Won Pat|Antonio B. Won Pat*",
    "YYZ": "Pearson~|Toronto Pearson*|Lester B. Pearson*",
    "YTZ": "Billy Bishop*|Toronto Island|Toronto City|Toronto Billy Bishop*",
    "YOW": "Macdonald-Cartier|Ottawa Macdonald-Cartier*",
    "YUL": "Trudeau|Montreal Trudeau*|Pierre Elliott Trudeau*|Dorval",
    "YYJ": "Victoria International|Victoria BC",
    "YXU": "London Ontario",
    "YHZ": "Halifax Stanfield*|Stanfield",
    "MEX": "Benito Juarez|Mexico City International|Mexico City Benito Juarez*",
    "NLU": "AIFA*|Felipe Angeles~|Santa Lucia",
    "PVR": "Gustavo Diaz Ordaz|Licenciado Gustavo Diaz Ordaz",
    "BJX": "Bajio|Del Bajio|Bajio International",
    "GUA": "La Aurora",
    "SAL": "Monsenor Oscar Arnulfo Romero|Oscar Arnulfo Romero|El Salvador",
    "SJO": "Juan Santamaria~",
    "LIR": "Daniel Oduber|Daniel Oduber Quiros|Guanacaste",
    "PTY": "Tocumen*",
    "HAV": "Jose Marti~",
    "NAS": "Lynden Pindling*",
    "MBJ": "Sangster*",
    "KIN": "Norman Manley*",
    "SDQ": "Las Americas",
    "SXM": "Princess Juliana*",
    "AUA": "Queen Beatrix*|Reina Beatrix*",
    "CUR": "Hato",
    "GRU": "Guarulhos|Sao Paulo Guarulhos*",
    "CGH": "Congonhas~",
    "VCP": "Viracopos*",
    "GIG": "Galeao*|Antonio Carlos Jobim|Tom Jobim|Rio de Janeiro Galeao*|Rio Galeao*",
    "SDU": "Santos Dumont~",
    "BSB": "Presidente Juscelino Kubitschek",
    "CNF": "Confins|Tancredo Neves",
    "EZE": "Ezeiza|Ministro Pistarini*|Buenos Aires Ezeiza*",
    "AEP": "Aeroparque*|Jorge Newbery*|Aeroparque Jorge Newbery*",
    "SCL": "Arturo Merino Benitez*|Pudahuel|Comodoro Arturo Merino Benitez",
    "LIM": "Jorge Chavez~",
    "BOG": "El Dorado",
    "MDE": "Jose Maria Cordova*",
    "UIO": "Mariscal Sucre",
    "ASU": "Silvio Pettirossi*",
    "MVD": "Carrasco",
    "LHR": "Heathrow*|London Heathrow*",
    "LGW": "Gatwick*|London Gatwick*",
    "STN": "Stansted*|London Stansted*",
    "LTN": "London Luton*",
    "LCY": "London City|City of London",
    "SEN": "London Southend",
    "PIK": "Prestwick",
    "LPL": "John Lennon~|Liverpool John Lennon*|Speke",
    "LBA": "Leeds Bradford~",
    "EMA": "East Midlands",
    "BHD": "George Best~|Belfast City|George Best Belfast City*",
    "NOC": "Ireland West",
    "CDG": "Charles de Gaulle*|De Gaulle|Roissy*|Paris Charles de Gaulle*|Paris Roissy*|Roissy Charles de Gaulle*",
    "ORY": "Orly*|Paris Orly*",
    "BVA": "Paris Beauvais*|Beauvais Tille|Paris Beauvais Tille",
    "LYS": "Saint Exupery|Lyon Saint Exupery*",
    "NCE": "Nice Cote d'Azur|Cote d'Azur",
    "TLS": "Blagnac",
    "BOD": "Merignac",
    "FRA": "Frankfurt Main|Rhein-Main",
    "BER": "Willy Brandt|Berlin Brandenburg|Brandenburg|Berlin Schonefeld*|Schonefeld",
    "MUC": "Franz Josef Strauss|Munich International",
    "DUS": "Dusseldorf International",
    "CGN": "Koln Bonn|Cologne Bonn~|Konrad Adenauer",
    "LEJ": "Leipzig Halle~",
    "FKB": "Baden|Karlsruhe Baden-Baden~",
    "ZRH": "Kloten",
    "GVA": "Cointrin",
    "BSL": "EuroAirport*|Euro Airport*|Basel Mulhouse|Basel Mulhouse Freiburg",
    "VIE": "Schwechat|Vienna Schwechat*",
    "SZG": "W. A. Mozart",
    "AMS": "Schiphol*|Amsterdam Schiphol*",
    "BRU": "Zaventem|Brussels National",
    "CRL": "Brussels Charleroi*|Brussels South",
    "LUX": "Findel",
    "CPH": "Kastrup*|Copenhagen Kastrup*",
    "OSL": "Gardermoen*|Oslo Gardermoen*",
    "BGO": "Flesland*",
    "TRD": "Vaernes*",
    "SVG": "Sola",
    "ARN": "Arlanda*|Stockholm Arlanda*",
    "BMA": "Bromma~|Stockholm Bromma*",
    "GOT": "Landvetter~|Gothenburg Landvetter*",
    "HEL": "Helsinki Vantaa*",
    "KEF": "Keflavik International*|Reykjavik Keflavik*",
    "MAD": "Barajas*|Madrid Barajas*|Adolfo Suarez*",
    "BCN": "El Prat*|Barcelona El Prat*|Josep Tarradellas*|Josep Tarradellas Barcelona-El Prat*",
    "PMI": "Son Sant Joan",
    "AGP": "Malaga Costa del Sol|Costa del Sol",
    "ALC": "Alicante Elche|Miguel Hernandez",
    "TFS": "Tenerife South|Reina Sofia|Tenerife Sur",
    "TFN": "Tenerife North|Los Rodeos*|Tenerife Norte",
    "ACE": "Cesar Manrique",
    "LIS": "Humberto Delgado*|Portela",
    "OPO": "Francisco Sa Carneiro|Sa Carneiro",
    "FNC": "Cristiano Ronaldo~",
    "FCO": "Fiumicino*|Leonardo da Vinci~|Rome Fiumicino*|Rome Leonardo da Vinci",
    "CIA": "Ciampino*|Rome Ciampino*",
    "MXP": "Malpensa*|Milan Malpensa*|Milano Malpensa*",
    "LIN": "Linate*|Milan Linate*|Milano Linate*",
    "BGY": "Orio al Serio*|Milan Bergamo*|Bergamo Orio al Serio*",
    "VCE": "Marco Polo*|Venice Marco Polo*",
    "NAP": "Capodichino*",
    "BLQ": "Guglielmo Marconi~",
    "FLR": "Peretola*|Amerigo Vespucci",
    "PSA": "Galileo Galilei~",
    "TRN": "Caselle",
    "GOA": "Cristoforo Colombo~",
    "CTA": "Fontanarossa*",
    "PMO": "Falcone Borsellino*|Punta Raisi",
    "BRI": "Karol Wojtyla",
    "ATH": "Eleftherios Venizelos*",
    "SKG": "Makedonia",
    "HER": "Nikos Kazantzakis",
    "SAW": "Sabiha Gokcen*|Istanbul Sabiha Gokcen*",
    "ESB": "Esenboga*",
    "ADB": "Adnan Menderes~",
    "PRG": "Vaclav Havel~|Prague Vaclav Havel*|Ruzyne",
    "BUD": "Ferihegy*|Ferenc Liszt~|Liszt Ferenc~",
    "WAW": "Chopin|Warsaw Chopin*|Okecie*|Frederic Chopin",
    "WMI": "Modlin*|Warsaw Modlin*",
    "KRK": "John Paul II|Krakow John Paul II*|Balice",
    "GDN": "Lech Walesa",
    "ZAG": "Franjo Tudman",
    "BEG": "Nikola Tesla|Belgrade Nikola Tesla*",
    "TIA": "Mother Teresa|Nene Tereza|Rinas",
    "OTP": "Otopeni*|Henri Coanda*|Bucharest Otopeni*",
    "KBP": "Boryspil",
    "SVO": "Sheremetyevo*|Moscow Sheremetyevo*",
    "DME": "Domodedovo|Moscow Domodedovo*",
    "VKO": "Vnukovo*|Moscow Vnukovo*",
    "LED": "Pulkovo*",
    "AER": "Adler",
    "SVX": "Koltsovo~",
    "OVB": "Tolmachevo*",
    "EVN": "Zvartnots",
    "GYD": "Heydar Aliyev",
    "NQZ": "Nursultan Nazarbayev*",
    "DWC": "Al Maktoum|Dubai World Central*",
    "AUH": "Zayed|Abu Dhabi International",
    "DOH": "Hamad International*",
    "RUH": "King Khalid",
    "JED": "King Abdulaziz",
    "DMM": "King Fahd",
    "AMM": "Queen Alia*",
    "BEY": "Rafic Hariri~|Beirut Rafic Hariri*",
    "TLV": "Ben Gurion*|Ben-Gurion*|Tel Aviv Ben Gurion*",
    "IKA": "Imam Khomeini",
    "THR": "Mehrabad*",
    "CMN": "Mohammed V|Casablanca Mohammed V*",
    "RAK": "Menara",
    "ALG": "Houari Boumediene*",
    "TUN": "Tunis Carthage",
    "DSS": "Blaise Diagne*",
    "ACC": "Kotoka*|Accra International",
    "LOS": "Murtala Muhammed*",
    "ABV": "Nnamdi Azikiwe~",
    "ADD": "Bole",
    "NBO": "Jomo Kenyatta~",
    "KGL": "Kanombe",
    "DAR": "Julius Nyerere~",
    "JRO": "Kilimanjaro International",
    "JNB": "O. R. Tambo*|OR Tambo*|Oliver Tambo|Johannesburg O. R. Tambo",
    "DUR": "King Shaka~",
    "HND": "Haneda*|Tokyo Haneda*|Tokyo International",
    "NRT": "Narita*|Tokyo Narita*",
    "KIX": "Kansai|Osaka Kansai*|Kansai International*",
    "ITM": "Osaka Itami*|Itami",
    "NGO": "Centrair*|Chubu|Nagoya Chubu",
    "CTS": "New Chitose*|Shin-Chitose*|Sapporo Chitose",
    "ICN": "Seoul Incheon*",
    "GMP": "Seoul Gimpo*|Gimpo",
    "PUS": "Gimhae",
    "PEK": "Beijing Capital",
    "PKX": "Daxing|Beijing Daxing",
    "PVG": "Pudong|Shanghai Pudong",
    "SHA": "Hongqiao|Shanghai Hongqiao",
    "CAN": "Baiyun|Guangzhou Baiyun",
    "SZX": "Bao'an|Shenzhen Bao'an",
    "HKG": "Chek Lap Kok*",
    "TPE": "Taoyuan|Taiwan Taoyuan|Taipei Taoyuan*",
    "TSA": "Songshan|Taipei Songshan",
    "SIN": "Changi*|Singapore Changi*",
    "KUL": "KLIA*|Kuala Lumpur Sepang",
    "JHB": "Senai",
    "BKK": "Suvarnabhumi*|Bangkok Suvarnabhumi*",
    "DMK": "Don Mueang*|Don Muang*|Bangkok Don Mueang*",
    "SGN": "Tan Son Nhat*",
    "HAN": "Noi Bai*",
    "MNL": "Ninoy Aquino~|NAIA*|Manila Ninoy Aquino*",
    "CEB": "Mactan|Mactan-Cebu*",
    "CGK": "Soekarno-Hatta*|Jakarta Soekarno-Hatta*",
    "DPS": "Ngurah Rai~|I Gusti Ngurah Rai~",
    "SUB": "Juanda*",
    "DEL": "Indira Gandhi*",
    "BOM": "Chhatrapati Shivaji|Chhatrapati Shivaji Maharaj",
    "BLR": "Kempegowda",
    "HYD": "Rajiv Gandhi*",
    "CCU": "Netaji Subhash Chandra Bose|Netaji Subhas Chandra Bose|Dum Dum",
    "AMD": "Sardar Vallabhbhai Patel",
    "GOI": "Dabolim*",
    "GOX": "Mopa|Manohar",
    "KTM": "Tribhuvan",
    "DAC": "Hazrat Shahjalal|Shahjalal",
    "CMB": "Bandaranaike~|Katunayake",
    "KHI": "Jinnah",
    "LHE": "Allama Iqbal",
    "SYD": "Kingsford Smith*|Sydney Kingsford Smith*|Mascot",
    "MEL": "Tullamarine*|Melbourne Tullamarine*",
    "AYQ": "Ayers Rock|Connellan",
}


# ---------------------------------------------------------------------------
# The list, read
# ---------------------------------------------------------------------------

_INTERNATIONAL = "international"
# Words that say what sort of airport it is, and nothing about which one.
_SORTS = frozenset({_INTERNATIONAL, "regional", "municipal", "domestic"})
# Names that end like this are no town's: "Dallas Love Field", "Albuquerque International Sunport".
_OWN_WORDS = frozenset({"airfield", "field", "jetport", "port", "sunport", _INTERNATIONAL})
_SAYS_IT = re.compile(r"airport|aeroparque|(?:airfield|field|jetport|sunport|space port)$", re.IGNORECASE)


@dataclass(frozen=True)
class Airport:
    """One of the airports in the list."""

    code: str  # "ORD"
    name: str  # "O'Hare International"
    lat: float
    lon: float
    size: float  # millions of passengers a year, roughly
    towns: tuple[str, ...]  # that it is the airport of; the first is where it stands
    country: str  # two letters

    @property
    def title(self) -> str:
        """"O'Hare International Airport (ORD)": the name an answer gives it, and that ``read`` knows."""
        return f"{self.name}{'' if _SAYS_IT.search(self.name) else ' Airport'} ({self.code})"

    def serves(self, names: Iterable[str]) -> bool:
        """Is it the airport of a town of one of these names (as ``norm`` writes them)?"""
        return not _served()[self.code].isdisjoint(names)

    def km(self, lat: float, lon: float) -> float:
        """How far a point is from it, in kilometres."""
        p1, p2 = math.radians(lat), math.radians(self.lat)
        a = (math.sin((p2 - p1) / 2) ** 2
             + math.cos(p1) * math.cos(p2) * math.sin(math.radians(self.lon - lon) / 2) ** 2)
        return 12742.0 * math.asin(min(1.0, math.sqrt(a)))


@cache
def listed() -> dict[str, Airport]:
    """All airports of the list, by their codes."""
    out: dict[str, Airport] = {}
    for country, lines in _LIST.items():
        for line in lines.split("\n"):
            facts, _, towns = line.partition(" = ")
            if towns:
                code, lat, lon, size, name = facts.split(" ", 4)
                out[code] = Airport(code, name, float(lat), float(lon), float(size),
                                    tuple(town.strip() for town in towns.split(";")), country)
    return out


@cache
def _served() -> dict[str, frozenset[str]]:
    """The towns of every airport, as ``norm`` writes them."""
    return {code: frozenset(map(norm, airport.towns)) for code, airport in listed().items()}


@dataclass(frozen=True)
class _Names:
    """The names of the airports as ``norm`` writes them, each with the code of the one it means."""

    said: dict[str, str]  # when somebody says "airport": "kennedy"
    alone: dict[str, str]  # by itself: "heathrow"
    local: dict[str, str]  # by itself, for the people around there: "midway"
    towns: frozenset[str]  # and the towns


@cache
def _names() -> _Names:
    said: dict[str, str] = {}
    alone: dict[str, str] = {}
    local: dict[str, str] = {}
    towns = frozenset().union(*_served().values())
    for code, airport in listed().items():
        own = norm(airport.name)
        said[own] = code
        if own.split()[-1] in _OWN_WORDS:
            alone[own] = code
        sort = next((word for word in own.split() if word in _SORTS), "")
        for name in filter(None, _ALSO.get(code, "").split("|")):
            key = norm(name.rstrip("*~"))
            table = alone if name.endswith("*") else local if name.endswith("~") else said
            for form in (key, f"{key} {sort}") if sort and key.split()[-1] not in _SORTS else (key,):
                said[form] = table[form] = code
    # "Portland International" is the one in Oregon by its name, and in Maine the one of Portland,
    # Maine: a name that is only a town's says no more than the town's does.
    for name in [name for name in said if name.endswith(f" {_INTERNATIONAL}")]:
        town = name.removesuffix(f" {_INTERNATIONAL}")
        if town in towns and _several(town):
            for table in (said, alone, local):
                table.pop(name, None)
    return _Names(said, alone, local, towns)


def _several(town: str) -> bool:
    """Do airports far from one another serve towns of this name?"""
    those = [listed()[code] for code, towns in _served().items() if town in towns]
    return any(one.km(those[0].lat, those[0].lon) > 2 * TOWN_KM for one in those[1:])


# ---------------------------------------------------------------------------
# What some words say
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Said:
    """What some words say about an airport: one by its name (``code``), the one of a town or near
    a place (``town``), or the user's own (neither). Both: one by its name, but if the ``rest``
    doesn't fit that, the one of a town of this name ("Logan airport, Logan, UT")."""

    code: str = ""  # "ORD"
    town: str = ""  # the town or place whose airport is asked for, as it was typed
    rest: str = ""  # what was said behind the name or the town, still to be checked ("Florida")
    nearest: bool = False  # "nearest", "closest": by distance, and not by how many people use it
    close: bool = False  # one near the town, and not the town's own ("airport near Yellowstone")
    thing: bool = False  # something else can be called so as well ("Hilton Chicago O'Hare Airport")
    local: bool = False  # only people around there call the airport by this name alone ("Midway")
    terminal: str = ""  # the terminal that was named as well: "Terminal 5"


# "(ORD)", "[LHR]", "(IATA: CDG, ICAO: LFPG)", "(ORD/KORD)"
_CODED = re.compile(r"\s*[(\[]\s*(?:IATA(?:\s+code)?\s*:?\s*)?([A-Z]{3})\s*"
                    r"(?:[,/;|]\s*(?:ICAO(?:\s+code)?\s*:?\s*)?[A-Z]{4}\s*)?[)\]]", re.IGNORECASE)
_AIRPORT = re.compile(r"\b(?:air\s?ports?|a[ée]roports?|aeropuertos?|aeroportos?|flughafen|luchthaven)\b", re.IGNORECASE)
_INTL = re.compile(r"\b(?:int['’]?l\b\.?|internacional|internazionale|internationale[rs]?\b)", re.IGNORECASE)
_THE = r"the(?!\s+(?:hague|dalles|villages|woodlands|colony|pas)\b)"  # (in those it is part of the town's name)
_LEAD = re.compile(rf"(?:{_THE}|my|our|an?|any|nearest|closest|nearby|main|biggest|largest|busiest|smallest)(?:\s+|$)",
                   re.IGNORECASE)
_SORT_OF = re.compile(r"(?:(?:big|small|local|major|international|regional|municipal|domestic|commercial)(?:\s+|$))+",
                      re.IGNORECASE)
_NEAREST = re.compile(r"\b(?:nearest|closest)\b", re.IGNORECASE)
_CLOSE = re.compile(r"\s*(?:near|around|by|close|next)\b", re.IGNORECASE)
# ("Indianapolis airport IN 46241" has the letters of a state there, and not the word.)
_LINK = re.compile(r"\s*(?:(?:closest|close|next)\s+to|nearest(?:\s+to)?|in(?!\s+\d)|near|at|of|for|to|by|from|around|serving|"
                   rf"d[eio]|da(?!\s+(?:nang|lat))|del|van)\s+(?:{_THE}\s+(?=\S))?|\s*d['’]", re.IGNORECASE)
_TO = r"(?:(?:(?:nearest|closest|close|next)\s+)?to|nearest|near|by|around|for|from)\s+"
_AROUND_HERE = re.compile(rf"\s*(?:{_TO}(?:me|us)|(?:{_TO})?(?:here|nearby|home|where\s+i\s+am|"  # ("Portland airport ME" is Maine's)
                          r"my\s+(?:location|place|house|home|area|position|address)))", re.IGNORECASE)
_FLIGHTS = ("International Terminal", "Domestic Terminal")  # only airports have those
# What stands at an airport or is called after it, and is not the airport. (Braunau is on the Inn.)
_AT_ONE = re.compile(r"(?<!-)\b(?:at|near|by|h[oô]tel|motel|(?<!\bam )inn|suites|parking|garage|lounge|rentals?)\b", re.IGNORECASE)
_POSSESSIVE = re.compile(r"['’`´]s?(?:\s+(?:main|own|big|biggest|largest|busiest|major|nearest|closest|local))*$", re.IGNORECASE)


def read(words: str, *, taken: int = 0) -> Said | None:
    """What these words say about an airport, None when they are about something else ("Airport
    Road", "Chicago", "Heathrow Express"). Three letters by themselves are None too: they can
    stand for much else (``Geo._by_letters``). ``taken``: how many terminals and codes were taken
    off the words already; nobody says more than ``MOST_TAKEN`` with one airport."""
    if len(words) > MAX_CHARS or taken > MOST_TAKEN:
        return None
    text = _INTL.sub(_INTERNATIONAL, " ".join(words.split()))
    # "JFK Terminal 4", "Heathrow departures" (and no terminal for ships): the reading that leaves
    # the fewest words over.
    at_doors = [_at_a_terminal(*parts, taken + 1) for parts in (told(text) if not taken else told(text, 0))]
    if any(at_doors):
        return min(filter(None, at_doors), key=lambda said: len(said.rest))
    coded = _CODED.search(text)
    if coded is not None:
        code = coded.group(1).upper()
        text = f"{text[:coded.start()]} {text[coded.end():]}".strip().replace(" ,", ",")
        if code in listed():
            return _confirmed(code, text, taken + 1)
    found = _AIRPORT.search(text)
    if found is not None:
        said = _with_the_word(text[:found.start()].strip(" ,-–"), text[found.end():])
        if said is None and not found.start() and not found.group().lower().startswith("air"):
            said = _with_the_word("", f" of {text[found.end():].strip()}")  # ("Flughafen Wien")
        return said
    head, rest = _comma(text)
    if norm(head).endswith(f" {_INTERNATIONAL}"):  # ("San Francisco International")
        said = _with_the_word(head, f", {rest}" if rest else "")
        return said if said is not None and (said.code or norm(said.town) in _names().towns) else None
    said = _named(head, rest, word=False)
    if said is None and rest:  # ("London, Heathrow")
        other, more = _comma(rest)
        said = _named(other, f"{head}, {more}" if more else head, word=False)
        said = said if said is not None and not said.rest else None
    return said


def coded(words: str) -> tuple[str, str]:
    """The code that stands in brackets behind the name of an airport, and the words without it:
    ("ORD", "Economy Parking, O'Hare Airport") for "Economy Parking, O'Hare Airport (ORD)"."""
    found = _CODED.search(words)
    if found is None or found.group(1).upper() not in listed() or _AIRPORT.search(words) is None:
        return "", words
    return found.group(1).upper(), _CODED.sub(" ", words, count=1).replace(" ,", ",").strip()


def _at_a_terminal(before: str, terminal: str, after: str, clear: bool, taken: int) -> Said | None:
    """The airport that is named in front of a terminal or behind it, where a name says "airport"
    without the word: "JFK Terminal 4", "Terminal B at Logan". (See ``terminals.told``.)"""
    link = _LINK.match(f" {after}")
    text = f"{_without_lead(before)}, {f' {after}'[link.end():] if link is not None else after}".strip(" ,")
    said = read(text, taken=taken)
    # (Green is the airport of Providence, but "Green Bay terminal" says nothing about it. A code
    # or a longer name does: "DTW McNamara Terminal", "John Wayne Delta terminal".)
    if (said is None or said.local) and (clear or " " in text or text.isupper()):
        said = _named(*_comma(text), word=True)
    town, rest = _comma(text)
    if said is None and terminal in _FLIGHTS and norm(town) in _names().towns:
        said = Said(town=town, rest=rest)  # ("Atlanta domestic terminal")
    if said is not None and said.code and _in_town(said.code, norm(terminal).removesuffix(" terminal")):
        terminal = ""  # ("O'Hare Chicago terminal")
    return replace(said, terminal=terminal) if said is not None else None


def _comma(text: str) -> tuple[str, str]:
    head, _, rest = text.partition(",")
    return head.strip(" -–"), rest.strip(" ,")


def _confirmed(code: str, text: str, taken: int) -> Said | None:
    """An airport by its code in brackets, unless the other words are about something else: "(ONT)"
    behind "London" is the province of Ontario."""
    said = read(text, taken=taken)
    if not text:
        return Said(code)
    found = _AIRPORT.search(text)
    head, _ = _comma(text[:found.start()] if found is not None else text)
    if listed()[code].serves({norm(_without_sorts(head))}):  # ("Paris (CDG)")
        return _followed(Said(code), text[found.end():]) if found is not None else Said(code)
    if said is not None and said.code == code and said.town and not said.thing:
        return Said(code)  # ("Kuwait International Airport (KWI), Kuwait City, Kuwait")
    if said is None or said.code or norm(said.town) in _names().towns:
        return said  # (nothing for "Economy Parking, O'Hare Airport (ORD)")
    return Said(code)


def _without_lead(words: str) -> str:
    """The words without "the", "nearest" and the like in front."""
    while (lead := _LEAD.match(words)) is not None:
        words = words[lead.end():]
    return words


def _without_sorts(name: str) -> str:
    """"Los Angeles International" without the word that says what sort of airport it is."""
    first, _, last = name.rpartition(" ")
    return first if norm(last) in _SORTS else name


def _with_the_word(before: str, after: str) -> Said | None:
    """What is meant by an airport, given the words before and after "airport"."""
    nearest = _NEAREST.search(before) is not None or _NEAREST.match(after.strip()) is not None
    name = _without_lead(before)
    if not name or _SORT_OF.fullmatch(name) is not None:  # (and "Big Bear" is a town)
        return _of_what(after, nearest)
    head, tail = _comma(name)
    if _AROUND_HERE.fullmatch(after) is not None:  # ("Chicago airport near me")
        after = ""
    link = _LINK.match(after)
    behind = after[link.end():] if link is not None else after
    behind = behind.strip(" ,-–")
    rest = ", ".join(filter(None, (tail, behind)))
    said = _named(head, rest, word=True)
    if said is None and tail:  # ("Chicago, O'Hare airport", and not "Terminal 4, JFK airport")
        said = _named(tail, head, word=True)
        if said is not None and said.rest:
            return None
    if said is not None:
        return _followed(said, after)
    if behind:  # ("Amsterdam Airport Schiphol", "London airport, Heathrow")
        said = _named(*_comma(f"{head} {behind}"), word=True)
        if said is not None:
            return said
    town = _without_sorts(head)
    if norm(town) not in _names().towns:
        if _AT_ONE.search(town) is not None:
            return None  # ("parking near Midway airport", "Hilton Garden Inn Austin Airport")
        town = _POSSESSIVE.sub("", town) or town
    if not any(map(str.isalpha, town)):
        return None
    said = _in_address(town, rest, _right_behind(after))
    if said.code:
        return said
    return replace(said, nearest=nearest, close=nearest, thing=norm(said.town) not in _names().towns and not nearest)


def _right_behind(after: str) -> str:
    """The words that follow "airport" with no comma or "in" before them: "parking" in "O'Hare
    airport parking, Chicago". They have to fit by themselves: no "Chicago" makes a car park the
    airport."""
    words = after.strip()
    return _comma(words)[0] if words[:1].isalpha() and _LINK.match(after) is None else ""


def _followed(said: Said, after: str) -> Said:
    """An airport of the list, with the words right behind "airport" still to be checked."""
    beside = _right_behind(after)
    if _in_town(said.code, beside):
        return said
    return _by_name(said.code, said.town, beside) if said.town else replace(said, rest=beside)


def _in_address(town: str, rest: str, beside: str) -> Said:
    """The airport of a town, when what was said behind it can be an address. That has the town in
    it once more ("Austin airport, Austin, TX"), or the one next to it where the airport stands
    ("Dallas airport, Irving, TX"). ``beside``: the words right behind "airport" (``_right_behind``)."""
    def named(words: str) -> str:  # ("bronx" for "the Bronx", but "the hague")
        name = norm(words)
        return name if name in _names().towns else name.removeprefix("the ")

    one = named(town)
    parts = [part.strip() for part in rest.split(",")]
    # (Without the street, or at least without the number in front: "8058 Zurich".)
    parts = [part for part in parts if not part[:1].isdigit()] or [part.lstrip("0123456789 ") or part for part in parts]
    for i, part in enumerate(parts[:1] if beside else parts):
        other, more = named(part), ", ".join(parts[i + 1:])
        both = [code for code, towns in _served().items() if {one, other} <= towns] if other != one else []
        if len(both) == 1:  # ("Newark airport, New York, NY": both towns have no other one)
            return Said(both[0])
        if other == one or both or (other in _names().towns and other.startswith(f"{one} ")):
            return Said(town=part, rest=more)
        if other.startswith(f"{one} "):  # ("austin airport austin tx")
            return Said(town=town, rest=", ".join(filter(None, (other.removeprefix(f"{one} "), more))))
    return Said(town=town, rest=beside or ", ".join(parts), thing=True)


def _of_what(after: str, nearest: bool) -> Said | None:
    """The same when nothing but "the", "nearest" and the like is in front of "airport"."""
    if not after.strip(" ,.?!") or _AROUND_HERE.fullmatch(after.rstrip(" .?!")) is not None:
        return Said(nearest=nearest)
    link = _LINK.match(after)
    head, rest = _comma(after[link.end():] if link is not None else after.lstrip(" ,-–"))
    head = head.removeprefix(f"{_INTERNATIONAL} ")  # ("Aeropuerto Internacional Benito Juárez")
    if link is None and _AT_ONE.search(head) is not None:
        return None  # ("Airport Inn" is a motel, and not in Innsbruck, INN)
    close = nearest or _CLOSE.match(after) is not None
    said = _named(head, rest, word=True)
    if said is not None:  # ("nearest airport to Hopkins, MN" is not Cleveland's)
        return replace(said, nearest=nearest, close=close) if said.town else said
    if link is None and not after.startswith(",") and norm(head) not in _names().towns:
        return None  # ("Airport Road", "airport parking")
    if not any(map(str.isalpha, head)):
        return None
    return Said(town=head, rest=rest, nearest=nearest, close=close)


def _named(words: str, rest: str, *, word: bool, split: int = 2) -> Said | None:
    """The airport that these words name, None when they name none. ``rest``: what was said behind
    them; it is dropped when it is a town of the airport's. ``word``: somebody said "airport", so
    names count that are something else by themselves ("Kennedy", "East Midlands"), and codes.
    ``split``: how many names and towns the words may be put together from, beside the first."""
    names = _names()
    name = norm(words)
    if not name or (name in names.towns and name not in names.alone):
        return None  # ("Newark", "Goa", "Las Vegas": a town's airport is looked for around the town)
    code = (names.said if word else names.alone).get(name, "")
    short = norm(_without_sorts(name))
    if not code and word and short not in names.towns:
        code = names.said.get(short, "") or _letters(short)
    if code and word:
        return _by_name(code, words, rest)
    if code:
        return Said(code, rest="" if _in_town(code, rest) else rest)
    if name in names.local:
        near = _in_town(names.local[name], rest)
        return Said(names.local[name], rest="" if near else rest, local=not rest)
    if rest and _letters(name) and _in_town(_letters(name), rest):  # ("JFK, New York")
        return Said(_letters(name))
    parts = name.split() if split else []
    for cut in range(1, len(parts)):  # ("London Heathrow", "Heathrow London", "Paris CDG")
        ends = (" ".join(parts[:cut]), " ".join(parts[cut:]))
        for one, other in (ends, ends[::-1]):
            if one == other:
                break  # ("Birmingham airport Birmingham" can be the one in Alabama)
            code = (names.said if word else names.alone).get(one) or names.local.get(one) or _letters(one)
            if code and (listed()[code].serves({other}) or _named(other, "", word=True, split=split - 1) == Said(code)):
                return Said(code, rest="" if _in_town(code, rest) else rest)
    return None


def _by_name(code: str, words: str, rest: str) -> Said:
    """An airport by its name (``words``), with what was said behind it. A town of its own settles
    it ("Logan airport, Boston, MA"), but not where the name says that town and no more: "Athens
    International Airport, Athens, GA" is not the one in Greece."""
    town = _without_sorts(words)
    said = _in_address(town, rest, "")
    if not without_codes(said.rest) or (said.thing and _in_town(code, rest)):
        return Said(code)
    return Said(code, town=town, rest=said.rest, thing=said.thing)


def _letters(name: str) -> str:
    """"ORD" for "ord", when it is the code of an airport in the list."""
    return name.upper() if len(name) == 3 and name.upper() in listed() else ""


def _in_town(code: str, rest: str) -> bool:
    """Do the words behind an airport's name say one of its towns ("Chicago, IL 60666")?"""
    parts = [norm(part) for part in rest.split(",")]
    return not any(parts) or code.lower() in parts or listed()[code].serves(parts)


# ---------------------------------------------------------------------------
# The airports around a point
# ---------------------------------------------------------------------------


def at_one(words: str, lat: float, lon: float) -> bool:
    """Does something stand at the airport that is in its name ("Hyatt Regency O'Hare")?"""
    names, said = _names(), f" {norm(words)} "
    return any(f" {name} " in said and listed()[code].km(lat, lon) <= FLOOR_KM
               for table in (names.alone, names.local) for name, code in table.items())


def drawn(airport: Airport, km: float) -> float:
    """How strongly an airport draws the people this far from it: ten times the passengers make up
    for three times the way."""
    return airport.size / max(km, FLOOR_KM) ** 2


def around(lat: float, lon: float, reach: float = REACH_KM) -> list[tuple[Airport, float]]:
    """The airports within ``reach`` kilometres of a point, each with its distance; the one that
    most people there use first."""
    out = [(airport, airport.km(lat, lon)) for airport in listed().values()]
    return sorted((pair for pair in out if pair[1] <= reach), key=lambda pair: -drawn(*pair))
