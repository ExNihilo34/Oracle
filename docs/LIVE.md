# Live information and your location

A model that runs on your own computer knows only what it learned before it was made. Ask it
about today's weather and it can only guess. Since Oracle 3.4 it doesn't have to: in any
ordinary chat the model can look things up, straight from free public services, and tell you
where its numbers came from.

## What you can ask

Just ask, the way you would ask a person. There is no switch per chat.

| Ask about… | For example | You get |
| --- | --- | --- |
| **The weather** | "Do I need an umbrella tomorrow?", "weather in Tokyo this week" | Now, the next hours and up to ten days; official warnings in the United States; air quality |
| **Places** | "a pharmacy near me", "sushi near Wrigley Field", "where is the nearest Costco?" | Up to eight places, the nearest first, with address, distance and direction, and opening hours, phone and website when the map has them. When you ask for a place by its name, the one called exactly that comes before places that only have the words in their name. "Airports near me" lists the ones with airline flights, not every airstrip |
| **Directions** | "how long is the drive to O'Hare?", "walk from Union Station to Navy Pier", "directions to the nearest gas station" | Distance, time and the turns, by car, on foot or by bike. The way to an airport ends at its terminal. "The nearest gas station", "Costco" and the like lead to the nearest one. A ferry on the way is named, with how long the crossing takes and how long the way without it would be. On foot and by bike the way over land is told unless it is much longer |
| **Public transit** (3.6) | "best transit route to Wrigley Field", "train to the airport, arriving by 5 pm" | Up to four connections: when to leave, the walk to the stop, the bus, train or ferry with its line and direction, where to change, when you arrive |
| **The time** | "what time is it in Sydney?" | The date and time there, and how far ahead or behind that is |
| **Currency** | "what is 250 dollars in yen?", "1 bitcoin in euros" | The amount at today's reference rate; cryptocurrencies at the price right now |
| **Prices** | "Apple's share price", "how is the S&P 500 doing?", "price of gold" | The price, the change today, the day's range (shares can be up to 15 minutes behind) |
| **Sports** | "did the Lakers win?", "Premier League table", "NFL games on Sunday" | Scores, schedules and standings: the big North American leagues and college sports, 19 soccer competitions, Formula 1, NASCAR, IndyCar, UFC, golf and tennis |
| **The news** | "what's in the news?", "latest on the space telescope" | The newest headlines with their sources, which the model can open and read when web search is on |

Every lookup shows as a step in the reply ("Checked the weather · Chicago") with its own icon.
The reply marks what it took from a lookup with a number like **[1]**; the numbered sources
under the reply open the forecast, the place on the map or the article.

For anything else that changes (a product's price in a shop, a company's opening hours, a
question no service above answers), switch on **Web search** for the chat (**+** in the message
box), or for every new chat with **Settings → Tools → On in new chats**.

## What it needs

* **A model that can use tools.** Most current models can. A model that can't simply answers
  without looking, as before.
* **A context size of 12K or more.** Below 16K the model gets the four lookups asked for most
  (weather, places, news, time); from 16K on, all eight. The Context button in the message box
  shows and changes the size.
* **An ordinary chat.** Project chats, threads, Council seats and screen control don't use live
  information.
* **Settings → Tools → Live information** switched on (it is, unless you switched it off).

Small models don't always think of looking. If one answers from memory, say "look it up" or
name the thing: "check the weather".

## Where you are

"Near me", "here" and a bare "what's the weather?" need a place. **Settings → Tools → Live
information → Your location**, on the computer that runs Oracle, has three choices:

* **Find it automatically** (the default). Oracle asks a public service which town your
  internet connection is in. That is approximate: usually your town, sometimes a neighbouring
  one, and somewhere else entirely behind a VPN. Oracle compares the answer with your
  computer's clock, and when the two are in different time zones it doesn't use the place and
  says so on the Settings page. **Check again** looks afresh.
* **I'll type it.** A city, an address or a postal code. This is the exact choice: with an
  address, "near me" measures from your door instead of from the middle of town. A ZIP or
  postal code stands for a point inside its own area, which in a big city is much closer to
  you than the middle of town.
* **Don't use my location.** Oracle asks no service where you are, and the model asks you for
  a place when it needs one.

The line under the choice says which place Oracle uses right now, or why it has none.

Some things to know:

* **A place in your message always wins.** "Weather in Paris" is about Paris wherever you are.
* **A whole state or province is not one place.** Florida has no single weather and Texas has
  two time zones. When you name a state of the United States, a province of Canada, a state of
  Australia or a nation of the United Kingdom by itself, Oracle answers for its largest city
  and says so ("Florida is a whole region, not one town. This is the weather in
  Jacksonville, its largest city"). Name a town for another part of it.
* **A whole country is not one place either.** "Weather in Japan" is answered for Tokyo, its
  capital, and the reply says so. Oracle knows the capitals of 235 countries and territories.
  For the few places whose capital is disputed it names none, answers for a point in the
  middle of the country and says that instead. "What time is it in Japan?" is simply Tokyo's
  time, because Japan has one clock; for a country with several (the United States, Russia,
  Australia) the reply adds that other parts can differ.
* **A name can belong to more than one place.** A name that is no big town means what most people
  mean by it: "Central Park" is the park in New York (not the hamlet of that name in Washington
  State), "Yosemite" the national park, "Bali" the island, and "LA", "DC" and "Vegas" are Los
  Angeles, Washington and Las Vegas. To find that out, Oracle asks Wikipedia what the name
  stands for and OpenStreetMap how well known each thing of that name is. A thing of that name
  in your own area still wins: for somebody in Chicago, "Hyde Park" is Chicago's. To pick
  another one, add the town, the state or the country: "Paris, Texas". Two letters are an
  American state before they are a country: "Richmond, CA" is in California, unless you are in
  Canada yourself.
* **Many towns share a name.** Oracle weighs how large each one is against how far away it is.
  "Springfield" is the one in Illinois for somebody in Chicago. "Columbus" is the one in Ohio for
  somebody in Cincinnati, although a much smaller one in Indiana is nearer. A town in your own
  country usually goes before one abroad, but not before a famous one: "Rome" is in Italy also
  for somebody in Atlanta, though Georgia has a Rome too. Where that leaves it open, Wikipedia
  and OpenStreetMap are asked here as well.
* **Some names stay open, and then the reply says so.** Naples is in Italy and in Florida.
  Oracle answers for the likelier one and names the others: "The name can mean more than one
  place. This is the weather in Santa Fe, New Mexico, United States; if Santa Fe, Argentina was
  meant, its full name will find it."
* **Airports go by the names people use.** Oracle has a list of 750 airports that airlines fly
  to. "O'Hare", "Heathrow" and "LAX" are airports, and so are "Chicago airport" and "JFK
  Terminal 4". "The airport" is the one that most people near you use. When many use another
  one too, the reply names it: "if Midway International Airport (MDW) was meant, its full name
  will find it". An airport that isn't in the list is looked for on the map. A state or a
  country behind the name counts: "Logan airport, Logan, Utah" is not Boston's. A hotel or a car
  park at an airport is a place of its own: "Grand Hyatt DFW Airport" is the hotel.
  "NYC", "ATL", "SLC" and a few more that people say for the city itself are the city; for the
  airport there, say "Atlanta airport".
* **Directions to an airport end at a terminal.** Name one the way people do: "Heathrow Terminal
  5", "the McNamara Terminal at DTW", "O'Hare international terminal". If you don't, or if the map
  doesn't know that one, the way leads to the largest one, and the reply says which that is and
  names the others.
* **One location for every device.** Oracle runs on your computer, so "here" means where that
  computer is, also when you write from your phone somewhere else. The model is told when a
  message came from another device, so when you are out, say where you are. Your phone's GPS
  is not used.
* **Machines that share chats.** When this machine shows the chats of another one (Settings →
  Machines), the chats run on that home machine, so they use its location and its
  live-information settings. Change them there.

**Units** (same Settings group): Automatic means degrees Fahrenheit and miles in the United
States, Celsius and kilometers elsewhere, and Celsius with miles in the United Kingdom. Any
device may change this one.

## What leaves your computer

Your chats stay on your computer. A lookup goes straight from the computer that runs Oracle to
the service that answers it. There is no account and no key (unless you add one of your own for Google), and nothing passes through a
server of Oracle's (there is none). A lookup sends only what it needs. Like any website you
open, each service also sees your internet address. None of what is asked is written to
Oracle's log.

| Lookup | What is sent | To |
| --- | --- | --- |
| Weather | A point on the map, rounded to about a kilometer | [Open-Meteo](https://open-meteo.com) (forecast and air quality); for places in the United States also the [National Weather Service](https://www.weather.gov) (warnings) |
| Finding a place you named | The words of the place: "Chicago", an address. So that what is near you comes first, OpenStreetMap's search also gets a box about 300 km (190 miles) wide around you, whose middle is your place rounded to about 10 km, and Photon gets your place rounded to about a kilometer. Wikipedia gets the name and nothing else | Open-Meteo's place search; [OpenStreetMap's search](https://nominatim.openstreetmap.org) (Nominatim) for addresses and sights; then [Photon](https://photon.komoot.io). A name by itself that is no big town ("Central Park", "Yosemite", "Bali") is also asked of [Wikipedia](https://en.wikipedia.org), which says what the name stands for and where that is, and of OpenStreetMap's search, which shows how well known each thing of that name is. So are three letters ("LAX"), and a name that several towns share ("Santa Fe"): Wikipedia first, and OpenStreetMap's search when that doesn't settle which town it is. It gets the name alone then, without the box around you. Which airport is meant is worked out on your computer; its three-letter code is then sent to Open-Meteo's place search, and to OpenStreetMap's search when that one doesn't know it, for its exact point |
| Finding a ZIP or postal code | The code and the two letters of your country ("60601", "us"), or of the US territory a code belongs to ("00601", "pr"). A code your country doesn't have is asked once more without a country | Open-Meteo's place search (the town and its time zone) and OpenStreetMap's search (the code's own point); [Zippopotam](https://www.zippopotam.us) when OpenStreetMap doesn't know the code or puts it in another town, and to confirm a US code that only OpenStreetMap lists |
| The name of the town at a point (for coordinates you type) | The point, rounded to about a kilometer | OpenStreetMap's search, Photon, BigDataCloud |
| Places nearby | What to look for (the kind of place, or the name you asked for) and a point rounded to about 100 meters | OpenStreetMap's search, Photon |
| Directions | The start and the end as exact points | [OSRM](https://project-osrm.org), run by the OpenStreetMap community in Germany. By car also OSRM's own demo server, when that one doesn't answer. On foot and by bike also [Transitous](https://transitous.org), when that one doesn't answer or its way takes a ferry |
| Directions to an airport, or to the nearest of a kind ("a pharmacy", "Costco") | The airport's own point, to find its terminals. Or, like "Places nearby", what to look for and the start rounded to about 100 meters | OpenStreetMap's search, Photon |
| Public transit | The start and the end as exact points, and the time you asked for | [Transitous](https://transitous.org), a free service run by volunteers. The timetables come from the transit agencies ([its sources](https://transitous.org/sources/)) |
| Places and directions with **your own Google Maps key** (only when you have added one) | The words you look for and a point; or the start, the end and the time | Google Maps, before the services above ([GOOGLE.md](GOOGLE.md#google-maps-key)) |
| The time somewhere | The words of the place (the time itself is worked out on your computer) | The place search above |
| Currency | The two currency codes | [Frankfurter](https://frankfurter.dev) (European Central Bank rates), ExchangeRate-API; for cryptocurrencies Coinbase, CoinGecko |
| Prices | The ticker symbol, or the name you asked for ("apple") | Yahoo Finance; for cryptocurrencies Coinbase |
| Sports | The league or the team | ESPN |
| News | The topic's words, and your country for the top stories | Bing News, Google News |
| Your location, found automatically | Nothing but the request itself: the service reads the internet address it came from | [ipwho.is](https://ipwho.is); when it doesn't answer, GeoJS, ipapi.is, ifconfig.co or ipinfo.io, one after the other |
| Web search (only when switched on) | The search words; the addresses of pages the model opens | Your own SearXNG when you have set one; Parallel, Exa or Tavily (can be switched off); Startpage, DuckDuckGo, Mojeek; as a last resort Bing News and Wikipedia |

How Oracle behaves towards these services:

* **It always says that it is Oracle.** Every request carries Oracle's own name
  (`OracleLocalAI`, with a link to this repository), the search pages of web search included.
  Oracle never poses as a browser. Some search pages are made for browsers and turn programs
  away; in December 2026 Startpage, DuckDuckGo and Mojeek all did. Since 3.11 Oracle therefore
  asks Parallel, Exa and Tavily first: search services made for programs, free and without an
  account. They get the search words and your internet address, not your name or your chat, and
  they may use the searches to improve their services. **Settings → Tools** has a switch that
  turns them off. Your own SearXNG (Settings → Tools) is always asked before all of them.
* **An address you type goes to its own site only.** When Oracle can't read a page it found by
  searching (it needs JavaScript, for example), it asks one of those three for the page's text.
  It never does that with an address you typed, and never when the site refused Oracle.
* It pauses between requests, keeps to a limit per hour for each service, remembers an answer
  for a while instead of asking twice, and leaves a service alone for 15 to 30 minutes after
  that service turned it away. It never tries again in disguise.
* The map data is © OpenStreetMap contributors; postal code points from Zippopotam come from
  GeoNames. From Wikipedia Oracle reads only which article a name leads to, the line that
  says what it is about, and its point on the map. Each result names its source, and the
  numbered sources under a reply open it.
* The two news services offer their feeds for personal, non-commercial use. Oracle asks them
  only when you ask for news.

### Switching it off

* **All of it:** Settings → Tools → **Live information** off. No lookup is offered to any model
  and no service is asked where you are.
* **Only the automatic location:** Your location → **Don't use my location**, or **I'll type it**.
* **Web search:** Settings → Tools → **Web search** off.

These can only be changed on the computer that runs Oracle, not from a phone.

## Honest limits

* **The map is OpenStreetMap**, made by volunteers. It has no ratings or reviews, and opening
  hours can be missing or out of date. (With a [Google Maps key](GOOGLE.md#google-maps-key) of
  your own, places come with Google's ratings and hours.) Distances to places are straight lines. Places are
  looked for up to about 50 kilometers (30 miles) around the point. When there is no place of
  the kind you asked for that close (a pharmacy in the middle of a national park), Oracle
  looks up to about 150 kilometers (93 miles) out and says that these are the nearest ones
  further away. A place you ask for by its name is looked for within the 50 kilometers.
* **"The best sushi" is not something the map knows.** Oracle can find places of a kind, and
  pick out the ones whose name or tags say sushi, vegan or open 24 hours. It can't rank them.
* **"The nearest" is measured in a straight line.** Across a river the next one can be quicker
  to reach, and the nearest one can be closed. The reply gives the opening hours when the map has
  them, and names the next two.
* **Directions by car know nothing about traffic** or closed roads, unless you add a
  [Google Maps key](GOOGLE.md#google-maps-key).
* **A route ends where the road or the path does.** When that is well short of the place, the
  reply says how far: the Statue of Liberty stands on an island.
* **Airports:** the list was written by hand, and how busy each airport is, is only roughly
  right. The terminals come from the map, under the names they have there. It doesn't know which
  airline is in which one, or it is out of date, or it has none at all. The reply says when a
  terminal was not found. Oracle doesn't know which one your flight uses, or any flight schedule.
  Asked for a flight, it tells the rough time in the air and which airports people would use.
* **Oracle doesn't know when a ferry sails or what it costs.** By car, the way around the water
  is only known when it is nearly as quick as the ferry; otherwise the reply names the ferry
  alone.
* **When no road leads there, a town of the same name may be meant.** "Drive to Paris", asked
  in Dallas, is answered with the way to Paris, Texas, and the reply says that there is none to
  the one in France.
* **Public transit is only as good as the timetables.** Transitous covers many cities and
  countries, not all of them; where an agency publishes live times, delays are included. Oracle
  knows no fares there. Gaps can be odd: in December 2026 it knew the subway to JFK's Howard Beach
  station but not the AirTrain, so "to JFK airport" found nothing. Naming a station nearby helps. Check the agency's own app before a trip that matters.
* **Walking and cycling directions in big cities can have few street names.** Where the map
  draws sidewalks and paths as lines of their own, without names, Oracle tells the distance,
  the time, the named streets along the way and which way the destination lies, and says that
  the rest is unnamed paths, instead of a list of "turn left, turn right".
* **Long drives are summed up.** A route with many turns tells its start, its end, every
  ferry and its longest stretches, and says how many turns it left out in between.
* **Automatic location is approximate**, as said above. Type your address for exact results.
* **Share prices can be up to 15 minutes behind.** Exchange rates are reference rates: a bank,
  a card or an exchange adds its own margin. Nothing here is advice.
* **Weather warnings** are the official ones for the United States only.
* **Headlines can be wrong or one-sided**; they are what news sites wrote. The news sections
  (business, sports, world…) come from Google News. When Google News turns Oracle away, they
  come from Bing News, and the reply names the service it used.
* **Free services come and go.** Where a second service exists for a kind of lookup, Oracle
  asks it when the first doesn't answer. When none does, the reply says so (see below)
  instead of guessing.

## When it doesn't work

* **The reply's summary says "Couldn't check the weather"** (or another "Couldn't…"), and a
  quiet line under the reply says the lookup didn't work this time: the service didn't answer
  or the computer wasn't connected to the internet. Open the step to read which. Ask again in
  a minute; the model was told that any number given without the lookup would be a guess.
* **"Oracle doesn't know where you are."** Name a place in your message, or set one in
  Settings → Tools → Live information → Your location.
* **The automatic place is wrong.** Choose **I'll type it** and enter your city or address.
  Behind a VPN the automatic place is where the VPN comes out.
* **The model never looks anything up.** Check that Live information is on, that the model can
  use tools and that its context size is 12K or more (see [What it needs](#what-it-needs)).
  In a project chat or a thread, lookups aren't offered.
* **"Web search was limited this time."** No search service answered, so the model got news
  headlines and Wikipedia only. **Settings → Tools → Test search** shows which search services
  work from your connection; one that turned Oracle away is tried again after 10 to 30
  minutes. It is normal for Startpage, DuckDuckGo and Mojeek to read "resting": they refuse
  programs that say what they are. As long as Parallel, Exa or Tavily reads "working", web search
  works; check that their switch is on. If they stop answering too, the way out is a SearXNG of your own: a free search program you run yourself, whose address
  goes into **Settings → Tools**. Oracle then asks it before anything else.
* **A ZIP code gives the wrong town.** Add the country or the state ("60601, USA"), or type
  the town's name. A code of digits alone is looked for in your own country first. The ZIP
  codes of Puerto Rico, the US Virgin Islands, Guam, American Samoa and the Northern Mariana
  Islands count as codes of the United States. A code your country doesn't have is looked for
  in other countries, and the answer then says where it was found ("There is no postal code
  12346 in the user's own country. This is 12346 in Ukraine"), because a mistyped code is the
  likelier reason. A US ZIP code that doesn't exist anywhere is reported as not found.
* **A name gives the wrong place.** Add the town, the state or the country ("Hyde Park,
  London", "Springfield, Missouri", "Georgia, USA"), or name a town in place of a state or a
  country. A famous name by itself means the famous place, unless something of that name is
  in your own area. When the name fits several towns, the reply lists the full names of the
  others: ask again with one of those.

For developers: the HTTP side is in [API.md](API.md#live-information-34), the modules in
[dev/MODULES.md](dev/MODULES.md).
