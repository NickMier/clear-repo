# -*- coding: utf-8 -*-
"""Songs to browse when nobody can think of one: (song, artist)."""
_LISTS = {
    "Party starters": """Mr. Brightside|The Killers;Sweet Caroline|Neil Diamond;Dancing Queen|ABBA;Don't Stop Believin'|Journey;I Wanna Dance with Somebody|Whitney Houston;Livin' on a Prayer|Bon Jovi;Shut Up and Dance|Walk the Moon;Uptown Funk|Mark Ronson and Bruno Mars;September|Earth, Wind & Fire;Come On Eileen|Dexys Midnight Runners;Man! I Feel Like a Woman!|Shania Twain;I'm Gonna Be (500 Miles)|The Proclaimers;Hey Ya!|Outkast;Valerie|Amy Winehouse;Murder on the Dancefloor|Sophie Ellis-Bextor;Pink Pony Club|Chappell Roan""",
    "Duets": """Don't Go Breaking My Heart|Elton John and Kiki Dee;Islands in the Stream|Kenny Rogers and Dolly Parton;Summer Nights|Grease;Shallow|Lady Gaga and Bradley Cooper;(I've Had) The Time of My Life|Bill Medley and Jennifer Warnes;Endless Love|Diana Ross and Lionel Richie;Ain't No Mountain High Enough|Marvin Gaye and Tammi Terrell;Under Pressure|Queen and David Bowie;Somethin' Stupid|Robbie Williams and Nicole Kidman;Señorita|Shawn Mendes and Camila Cabello;Up Where We Belong|Joe Cocker and Jennifer Warnes;I Got You Babe|Sonny and Cher;Die with a Smile|Lady Gaga and Bruno Mars;APT.|Rosé and Bruno Mars""",
    "Kids and films": """Let It Go|Frozen;How Far I'll Go|Moana;You're Welcome|Moana;We Don't Talk About Bruno|Encanto;A Million Dreams|The Greatest Showman;This Is Me|The Greatest Showman;Golden|KPop Demon Hunters;Hakuna Matata|The Lion King;I Just Can't Wait to Be King|The Lion King;Under the Sea|The Little Mermaid;You've Got a Friend in Me|Toy Story;Friend Like Me|Aladdin;A Whole New World|Aladdin;Defying Gravity|Wicked;Popular|Wicked;Try Everything|Zootopia""",
    "Scottish favourites": """I'm Gonna Be (500 Miles)|The Proclaimers;Sunshine on Leith|The Proclaimers;Loch Lomond|Runrig;Flower of Scotland|The Corries;Yes Sir, I Can Boogie|Baccara;Caledonia|Dougie MacLean;Shout|Lulu;Don't You (Forget About Me)|Simple Minds;Someone You Loved|Lewis Capaldi;Love Is All Around|Wet Wet Wet;Why Does It Always Rain on Me?|Travis;Perfect|Fairground Attraction;Suddenly I See|KT Tunstall;Shang-a-Lang|Bay City Rollers""",
    "60s and 70s": """Hey Jude|The Beatles;Twist and Shout|The Beatles;Brown Eyed Girl|Van Morrison;Son of a Preacher Man|Dusty Springfield;These Boots Are Made for Walkin'|Nancy Sinatra;My Girl|The Temptations;I Will Survive|Gloria Gaynor;Bohemian Rhapsody|Queen;Mamma Mia|ABBA;Rocket Man|Elton John;Dreams|Fleetwood Mac;Jolene|Dolly Parton;American Pie|Don McLean;Hotel California|Eagles;Take Me Home, Country Roads|John Denver;Piano Man|Billy Joel""",
    "80s": """Total Eclipse of the Heart|Bonnie Tyler;Girls Just Want to Have Fun|Cyndi Lauper;Billie Jean|Michael Jackson;Like a Prayer|Madonna;Take On Me|a-ha;Wake Me Up Before You Go-Go|Wham!;Eye of the Tiger|Survivor;The Best|Tina Turner;Africa|Toto;Never Gonna Give You Up|Rick Astley;Sweet Child o' Mine|Guns N' Roses;Every Breath You Take|The Police;It's Raining Men|The Weather Girls;Footloose|Kenny Loggins;Alone|Heart;Tainted Love|Soft Cell""",
    "90s": """Wonderwall|Oasis;Don't Look Back in Anger|Oasis;Wannabe|Spice Girls;Angels|Robbie Williams;...Baby One More Time|Britney Spears;I Want It That Way|Backstreet Boys;Torn|Natalie Imbruglia;My Heart Will Go On|Celine Dion;I Will Always Love You|Whitney Houston;Zombie|The Cranberries;Ironic|Alanis Morissette;Believe|Cher;Tubthumping|Chumbawamba;Never Ever|All Saints;Creep|Radiohead;Losing My Religion|R.E.M.""",
    "2000s": """Mr. Brightside|The Killers;Rehab|Amy Winehouse;Toxic|Britney Spears;Can't Get You Out of My Head|Kylie Minogue;Crazy in Love|Beyoncé;Since U Been Gone|Kelly Clarkson;Complicated|Avril Lavigne;Dakota|Stereophonics;Chasing Cars|Snow Patrol;Teenage Dirtbag|Wheatus;Lose Yourself|Eminem;Umbrella|Rihanna;Love Story|Taylor Swift;Sex on Fire|Kings of Leon;Unwritten|Natasha Bedingfield;Bring Me to Life|Evanescence""",
    "2010s to now": """Someone Like You|Adele;Rolling in the Deep|Adele;Shake It Off|Taylor Swift;Cruel Summer|Taylor Swift;Perfect|Ed Sheeran;Call Me Maybe|Carly Rae Jepsen;Firework|Katy Perry;Just the Way You Are|Bruno Mars;Take Me to Church|Hozier;Levitating|Dua Lipa;As It Was|Harry Styles;Flowers|Miley Cyrus;drivers license|Olivia Rodrigo;Espresso|Sabrina Carpenter;Birds of a Feather|Billie Eilish;Good Luck, Babe!|Chappell Roan""",
    "Christmas": """All I Want for Christmas Is You|Mariah Carey;Fairytale of New York|The Pogues and Kirsty MacColl;Last Christmas|Wham!;Merry Xmas Everybody|Slade;I Wish It Could Be Christmas Everyday|Wizzard;Driving Home for Christmas|Chris Rea;Rockin' Around the Christmas Tree|Brenda Lee;Jingle Bell Rock|Bobby Helms;Feliz Navidad|José Feliciano;Stay Another Day|East 17;Merry Christmas Everyone|Shakin' Stevens;Step into Christmas|Elton John;Santa Tell Me|Ariana Grande;White Christmas|Bing Crosby;It's Beginning to Look a Lot Like Christmas|Michael Bublé;Baby, It's Cold Outside|Tom Jones and Cerys Matthews""",
}


def lists(month):
    """[{'name', 'songs': [[song, artist]]}]; Christmas comes first in December and is left out from February."""
    names = [n for n in _LISTS if n != "Christmas"]
    if month >= 11 or month == 1:
        names.insert(0 if month == 12 else len(names), "Christmas")
    return [{"name": n, "songs": [s.split("|") for s in _LISTS[n].split(";")]} for n in names]


# With the ones to browse, enough for an evening of random songs without repeats
_MORE_CHRISTMAS = """Wonderful Christmastime|Paul McCartney;Do They Know It's Christmas?|Band Aid;Happy Xmas (War Is Over)|John Lennon;Lonely This Christmas|Mud;Mistletoe and Wine|Cliff Richard;Saviour's Day|Cliff Richard;Stop the Cavalry|Jona Lewie;2000 Miles|The Pretenders;A Spaceman Came Travelling|Chris de Burgh;In Dulci Jubilo|Mike Oldfield;Walking in the Air|Aled Jones;I Believe in Father Christmas|Greg Lake;Christmas Time (Don't Let the Bells End)|The Darkness;Christmas Lights|Coldplay;One More Sleep|Leona Lewis;Underneath the Tree|Kelly Clarkson;Mistletoe|Justin Bieber;Christmas Wrapping|The Waitresses;Christmas (Baby Please Come Home)|Darlene Love;Sleigh Ride|The Ronettes;Let It Snow! Let It Snow! Let It Snow!|Dean Martin;The Christmas Song|Nat King Cole;Holly Jolly Christmas|Burl Ives;It's the Most Wonderful Time of the Year|Andy Williams;Santa Baby|Kylie Minogue;Run Rudolph Run|Chuck Berry;Blue Christmas|Elvis Presley;Santa Claus Is Comin' to Town|The Jackson 5;Thank God It's Christmas|Queen;Little Saint Nick|The Beach Boys;Snowman|Sia;Merry Christmas|Ed Sheeran and Elton John;Santa's Coming for Us|Sia;Like It's Christmas|Jonas Brothers;Cozy Little Christmas|Katy Perry;Winter Wonderland|Tony Bennett"""


def christmas():
    """[(song, artist)] for random songs at Christmas."""
    return [tuple(s.split("|")) for s in (_LISTS["Christmas"] + ";" + _MORE_CHRISTMAS).split(";")]


def christmas_time(today):
    """The same days as ClearStream's Christmas films: 1 December to 6 January. today: a time.localtime()"""
    return today.tm_mon == 12 or today.tm_mon == 1 and today.tm_mday <= 6
