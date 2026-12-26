# -*- coding: utf-8 -*-
"""Songs to browse when nobody can think of one: song|artist|the year this artist's version first came out."""
_LISTS = {
    "Party starters": """Mr. Brightside|The Killers|2003;Sweet Caroline|Neil Diamond|1969;Dancing Queen|ABBA|1976;Don't Stop Believin'|Journey|1981;I Wanna Dance with Somebody|Whitney Houston|1987;Livin' on a Prayer|Bon Jovi|1986;Shut Up and Dance|Walk the Moon|2014;Uptown Funk|Mark Ronson and Bruno Mars|2014;September|Earth, Wind & Fire|1978;Come On Eileen|Dexys Midnight Runners|1982;Man! I Feel Like a Woman!|Shania Twain|1997;I'm Gonna Be (500 Miles)|The Proclaimers|1988;Hey Ya!|Outkast|2003;Valerie|Amy Winehouse|2007;Murder on the Dancefloor|Sophie Ellis-Bextor|2001;Pink Pony Club|Chappell Roan|2020""",
    "Duets": """Don't Go Breaking My Heart|Elton John and Kiki Dee|1976;Islands in the Stream|Kenny Rogers and Dolly Parton|1983;Summer Nights|Grease|1978;Shallow|Lady Gaga and Bradley Cooper|2018;(I've Had) The Time of My Life|Bill Medley and Jennifer Warnes|1987;Endless Love|Diana Ross and Lionel Richie|1981;Ain't No Mountain High Enough|Marvin Gaye and Tammi Terrell|1967;Under Pressure|Queen and David Bowie|1981;Somethin' Stupid|Robbie Williams and Nicole Kidman|2001;Señorita|Shawn Mendes and Camila Cabello|2019;Up Where We Belong|Joe Cocker and Jennifer Warnes|1982;I Got You Babe|Sonny and Cher|1965;Die with a Smile|Lady Gaga and Bruno Mars|2024;APT.|Rosé and Bruno Mars|2024""",
    "Kids and films": """Let It Go|Frozen|2013;How Far I'll Go|Moana|2016;You're Welcome|Moana|2016;We Don't Talk About Bruno|Encanto|2021;A Million Dreams|The Greatest Showman|2017;This Is Me|The Greatest Showman|2017;Golden|KPop Demon Hunters|2025;Hakuna Matata|The Lion King|1994;I Just Can't Wait to Be King|The Lion King|1994;Under the Sea|The Little Mermaid|1989;You've Got a Friend in Me|Toy Story|1995;Friend Like Me|Aladdin|1992;A Whole New World|Aladdin|1992;Defying Gravity|Wicked|2003;Popular|Wicked|2003;Try Everything|Zootopia|2016""",
    "Scottish favourites": """I'm Gonna Be (500 Miles)|The Proclaimers|1988;Sunshine on Leith|The Proclaimers|1988;Loch Lomond|Runrig|1979;Flower of Scotland|The Corries|1974;Yes Sir, I Can Boogie|Baccara|1977;Caledonia|Dougie MacLean|1978;Shout|Lulu|1964;Don't You (Forget About Me)|Simple Minds|1985;Someone You Loved|Lewis Capaldi|2018;Love Is All Around|Wet Wet Wet|1994;Why Does It Always Rain on Me?|Travis|1999;Perfect|Fairground Attraction|1988;Suddenly I See|KT Tunstall|2004;Shang-a-Lang|Bay City Rollers|1974""",
    "60s and 70s": """Hey Jude|The Beatles|1968;Twist and Shout|The Beatles|1963;Brown Eyed Girl|Van Morrison|1967;Son of a Preacher Man|Dusty Springfield|1968;These Boots Are Made for Walkin'|Nancy Sinatra|1965;My Girl|The Temptations|1964;I Will Survive|Gloria Gaynor|1978;Bohemian Rhapsody|Queen|1975;Mamma Mia|ABBA|1975;Rocket Man|Elton John|1972;Dreams|Fleetwood Mac|1977;Jolene|Dolly Parton|1973;American Pie|Don McLean|1971;Hotel California|Eagles|1976;Take Me Home, Country Roads|John Denver|1971;Piano Man|Billy Joel|1973""",
    "80s": """Total Eclipse of the Heart|Bonnie Tyler|1983;Girls Just Want to Have Fun|Cyndi Lauper|1983;Billie Jean|Michael Jackson|1982;Like a Prayer|Madonna|1989;Take On Me|a-ha|1985;Wake Me Up Before You Go-Go|Wham!|1984;Eye of the Tiger|Survivor|1982;The Best|Tina Turner|1989;Africa|Toto|1982;Never Gonna Give You Up|Rick Astley|1987;Sweet Child o' Mine|Guns N' Roses|1987;Every Breath You Take|The Police|1983;It's Raining Men|The Weather Girls|1982;Footloose|Kenny Loggins|1984;Alone|Heart|1987;Tainted Love|Soft Cell|1981""",
    "90s": """Wonderwall|Oasis|1995;Don't Look Back in Anger|Oasis|1995;Wannabe|Spice Girls|1996;Angels|Robbie Williams|1997;...Baby One More Time|Britney Spears|1998;I Want It That Way|Backstreet Boys|1999;Torn|Natalie Imbruglia|1997;My Heart Will Go On|Celine Dion|1997;I Will Always Love You|Whitney Houston|1992;Zombie|The Cranberries|1994;Ironic|Alanis Morissette|1995;Believe|Cher|1998;Tubthumping|Chumbawamba|1997;Never Ever|All Saints|1997;Creep|Radiohead|1992;Losing My Religion|R.E.M.|1991""",
    "2000s": """Mr. Brightside|The Killers|2003;Rehab|Amy Winehouse|2006;Toxic|Britney Spears|2003;Can't Get You Out of My Head|Kylie Minogue|2001;Crazy in Love|Beyoncé|2003;Since U Been Gone|Kelly Clarkson|2004;Complicated|Avril Lavigne|2002;Dakota|Stereophonics|2005;Chasing Cars|Snow Patrol|2006;Teenage Dirtbag|Wheatus|2000;Lose Yourself|Eminem|2002;Umbrella|Rihanna|2007;Love Story|Taylor Swift|2008;Sex on Fire|Kings of Leon|2008;Unwritten|Natasha Bedingfield|2004;Bring Me to Life|Evanescence|2003""",
    "2010s to now": """Someone Like You|Adele|2011;Rolling in the Deep|Adele|2010;Shake It Off|Taylor Swift|2014;Cruel Summer|Taylor Swift|2019;Perfect|Ed Sheeran|2017;Call Me Maybe|Carly Rae Jepsen|2011;Firework|Katy Perry|2010;Just the Way You Are|Bruno Mars|2010;Take Me to Church|Hozier|2013;Levitating|Dua Lipa|2020;As It Was|Harry Styles|2022;Flowers|Miley Cyrus|2023;drivers license|Olivia Rodrigo|2021;Espresso|Sabrina Carpenter|2024;Birds of a Feather|Billie Eilish|2024;Good Luck, Babe!|Chappell Roan|2024""",
    "Christmas": """All I Want for Christmas Is You|Mariah Carey|1994;Fairytale of New York|The Pogues and Kirsty MacColl|1987;Last Christmas|Wham!|1984;Merry Xmas Everybody|Slade|1973;I Wish It Could Be Christmas Everyday|Wizzard|1973;Driving Home for Christmas|Chris Rea|1986;Rockin' Around the Christmas Tree|Brenda Lee|1958;Jingle Bell Rock|Bobby Helms|1957;Feliz Navidad|José Feliciano|1970;Stay Another Day|East 17|1994;Merry Christmas Everyone|Shakin' Stevens|1985;Step into Christmas|Elton John|1973;Santa Tell Me|Ariana Grande|2014;White Christmas|Bing Crosby|1942;It's Beginning to Look a Lot Like Christmas|Michael Bublé|2011;Baby, It's Cold Outside|Tom Jones and Cerys Matthews|1999""",
}


def lists(month):
    """[{'name', 'songs': [[song, artist]]}]; Christmas comes first in December and is left out from February."""
    names = [n for n in _LISTS if n != "Christmas"]
    if month >= 11 or month == 1:
        names.insert(0 if month == 12 else len(names), "Christmas")
    return [{"name": n, "songs": [s.split("|")[:2] for s in _LISTS[n].split(";")]} for n in names]


# With the ones to browse, enough for an evening of random songs without repeats
_MORE_CHRISTMAS = """Wonderful Christmastime|Paul McCartney|1979;Do They Know It's Christmas?|Band Aid|1984;Happy Xmas (War Is Over)|John Lennon|1971;Lonely This Christmas|Mud|1974;Mistletoe and Wine|Cliff Richard|1988;Saviour's Day|Cliff Richard|1990;Stop the Cavalry|Jona Lewie|1980;2000 Miles|The Pretenders|1983;A Spaceman Came Travelling|Chris de Burgh|1975;In Dulci Jubilo|Mike Oldfield|1975;Walking in the Air|Aled Jones|1985;I Believe in Father Christmas|Greg Lake|1975;Christmas Time (Don't Let the Bells End)|The Darkness|2003;Christmas Lights|Coldplay|2010;One More Sleep|Leona Lewis|2013;Underneath the Tree|Kelly Clarkson|2013;Mistletoe|Justin Bieber|2011;Christmas Wrapping|The Waitresses|1981;Christmas (Baby Please Come Home)|Darlene Love|1963;Sleigh Ride|The Ronettes|1963;Let It Snow! Let It Snow! Let It Snow!|Dean Martin|1959;The Christmas Song|Nat King Cole|1946;Holly Jolly Christmas|Burl Ives|1964;It's the Most Wonderful Time of the Year|Andy Williams|1963;Santa Baby|Kylie Minogue|2000;Run Rudolph Run|Chuck Berry|1958;Blue Christmas|Elvis Presley|1957;Santa Claus Is Comin' to Town|The Jackson 5|1970;Thank God It's Christmas|Queen|1984;Little Saint Nick|The Beach Boys|1963;Snowman|Sia|2017;Merry Christmas|Ed Sheeran and Elton John|2021;Santa's Coming for Us|Sia|2017;Like It's Christmas|Jonas Brothers|2019;Cozy Little Christmas|Katy Perry|2018;Winter Wonderland|Tony Bennett|1968"""


def christmas():
    """[(song, artist)] for random songs at Christmas."""
    return [tuple(s.split("|")[:2]) for s in (_LISTS["Christmas"] + ";" + _MORE_CHRISTMAS).split(";")]


def years():
    """{(song, artist): year}"""
    rows = (s.split("|") for one in list(_LISTS.values()) + [_MORE_CHRISTMAS] for s in one.split(";"))
    return {(song, artist): year for song, artist, year in rows}


def christmas_time(today):
    """The same days as ClearStream's Christmas films: 1 December to 6 January. today: a time.localtime()"""
    return today.tm_mon == 12 or today.tm_mon == 1 and today.tm_mday <= 6
