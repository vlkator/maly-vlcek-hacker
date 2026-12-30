# Malý Vlček hacker – test domácí sítě

**Česky** · [English](#english)

**Každým klikem vystřelíš skutečný příkaz do své domácí sítě. Kolik jich projde?**

![Malý Vlček střílí příkazy na router](docs/screenshot.png)

Malý Vlček buší do Enteru a z okna Claude létají příkazy na tvůj router a pak na tvoje zařízení. Každý výstřel je skutečný, ale neškodný bezpečnostní test:

- **Odrazí se:** tenhle vstup je zavřený.
- **Proletí:** něco je otevřené. Router vystřelí okno, kde se dočteš, co se našlo a jak to opravit.

Verze 0.4. Nápad a návrh: [Vlček](https://github.com/vlkator) · Programování: Claude

## Instalace

Potřebuješ [Claude Code](https://code.claude.com) na počítači ve své domácí síti a Python 3.8 nebo novější. Nejjednodušší je napsat Claude Code:

> Nainstaluj skill z https://github.com/vlkator/maly-vlcek-hacker: zkopíruj složku skills/maly-vlcek-hacker do ~/.claude/skills/maly-vlcek-hacker. Pak mi ukaž uvítání z jeho SKILL.md.

Nebo na Macu vlož do Terminálu:

```
mkdir -p ~/.claude/skills && curl -fL https://github.com/vlkator/maly-vlcek-hacker/releases/latest/download/maly-vlcek-hacker.zip -o /tmp/maly-vlcek-hacker.zip && unzip -o /tmp/maly-vlcek-hacker.zip -d ~/.claude/skills
```

Nebo ručně: stáhni [maly-vlcek-hacker.zip](https://github.com/vlkator/maly-vlcek-hacker/releases/latest/download/maly-vlcek-hacker.zip) a složku `maly-vlcek-hacker` z něj rozbal do `~/.claude/skills/` (na Windows `%USERPROFILE%\.claude\skills\`).

V chatu Claude na webu nebo v mobilu hra nefunguje, protože odtud na tvoji síť nevidí.

## Ovládání

Stačí Claude napsat:

| Napiš | Co se stane |
|---|---|
| **Spusť hru** | Hra se otevře v prohlížeči |
| **Ukázka** | Hra na vymyšlené síti, nic se neposílá |
| **Výsledky** | Claude vysvětlí poslední test |
| **Nápověda** nebo `/maly-vlcek-hacker` | Ukáže přehled a příběh hry |
| **Odinstalovat** | Claude hru smaže, a když chceš, i uložené výsledky |

Když Claude skill hned po instalaci nezná, začni novou relaci. Ručně hru odstraníš smazáním složky `~/.claude/skills/maly-vlcek-hacker` a výsledky smazáním `~/.maly-vlcek-hacker`.

Když na konci hry klikneš na „Ukončit a předat Claude“, Claude ti výsledky shrne a nabídne pomoc s opravou.

**Bez Claude:** stáhni celý projekt a dvakrát klikni na `Start-Mac.command` nebo `Start-Windows.bat`. Systém může při prvním spuštění varovat před staženým souborem.

## Pět levelů

![Závěrečný boss je jen simulace](docs/boss.png)

| Level | Co se testuje |
|---|---|
| 1. Rozcvička | Zastaralé služby, které má mít zavřené skoro každý router |
| 2. Staré dveře | Telnet, FTP, SSH, sdílení souborů a vzdálený přístup |
| 3. Mozek routeru | Šifrování Wi-Fi, administrace, UPnP a brány do internetu |
| 4. Zařízení v síti | Jeden výstřel na každé připojené zařízení. Když se žádné neozve, trénuješ na označených cvičných cílech, které se nepočítají |
| 5. Boss | **Simulovaný útok**, do sítě se nic neposílá. Boss útočí sám a nejvíc tam, kde testy něco našly. Buš do Enteru, nebo prohraješ |

**Kolik se toho otestuje, si vybereš:** 3 až 15 výstřelů na level, výchozí je 7. Každý výstřel navíc zkusí další skutečný vstup. Od 8 výstřelů se na každém zařízení zkouší 40 portů místo 20.

Pod hrou běží terminál, který ukazuje, co se opravdu posílá a co se vrací. Na Macu se systém může zeptat na přístup k místní síti, klikni na Povolit.

## Co hra nikdy nedělá

- Nehádá hesla, neútočí, neodposlouchává a nemění žádné nastavení.
- Nesahá na veřejné adresy ani nic mimo tvoji místní síť (nejvýš 254 adres).
- Sama nikam neposílá výsledky. Počítač se jen zeptá svého obvyklého serveru DNS na jména místních zařízení. Výsledky zůstanou v `~/.maly-vlcek-hacker/`. Když je předáš Claude, přečte si je včetně názvů zařízení a místních adres.

## Na co si dát pozor

- **Testuj jen svoji síť, nebo síť, ke které máš svolení majitele.** Testování cizí sítě může být trestné.
- Otevřený port je vstup, který stojí za kontrolu, ne důkaz zranitelnosti. Dobrá známka zase není záruka bezpečí: test běží zevnitř sítě, zkouší jen vybrané porty a spící zařízení může minout.
- Celá hra je vyzkoušená na macOS. Na Windows zatím běžely jen automatické testy. [Napiš, jak ti to šlo](https://github.com/vlkator/maly-vlcek-hacker/issues), ale nezveřejňuj svůj report ani adresy.

## Jak hra vznikla

Jednou, když jsem kolem třetí ráno odcházel od kolegy Clauda spát, mě ještě napadlo: dokázal by otestovat mou Wi-Fi jako hru? A tak jsem zase vylezl z postele a do čtyř ráno napsal základ toho, co mě napadlo. Přes den jsem to doladil a spustil. Nápad je můj, ale dílo je hlavně kolegy Clauda.

Koukni i na další projekty, třeba [www.planpreziti.cz](https://www.planpreziti.cz).

---

# English

*Little Vlček Hacker: a home network test you play.* Version 0.4, by [Vlček](https://github.com/vlkator) and Claude.

**Every click fires a real command into your home network. How many get through?**

Little Vlček bangs on Enter, and commands fly out of a Claude window at your router and then at your devices. Each shot is a real, harmless security check:

- **It bounces off:** that way in is closed.
- **It flies through:** something is open. The router spits out a window that says what was found and how to fix it.

### Five levels

Your hacker has enough arm strength for the shots in each level. If nothing gets through, the calibre goes up. If something does, you keep the old calibre and carry on, so the check is always complete.

| Level | Tests |
|---|---|
| 1. Warm-up | Outdated services that nearly every router keeps closed |
| 2. Old doors | Telnet, FTP, SSH, file sharing, remote access |
| 3. The router's brain | Wi-Fi encryption, admin page, UPnP, internet openings |
| 4. Devices | One shot for each connected device. If none answers, you train on clearly marked practice targets that do not count |
| 5. Boss | **Simulated attack.** Nothing is sent to your network. The boss attacks on its own and hits hardest where levels 1–4 found something. Bash Enter to recharge the firewall and shoot back, or lose |

**You choose how much to test:** 3 to 15 shots per level, 7 by default. Each extra shot tries another real way in, from the most important to the rarest. More than 7 shots also doubles the ports tried on every device, from 20 to 40.

A terminal under the game shows what is really sent and what comes back, for example `TCP connect 192.168.1.1:23` and `RST: refused, closed`. The full log is one click away.

On a Mac, the system may ask for permission to use the local network. The game waits until you allow it.

When you finish, Claude explains the results and helps you fix them. The game is in English and Czech.

### Install

You need [Claude Code](https://code.claude.com) running on a computer in your home network, and Python 3.8 or later.

It is a plain skill: one folder, nothing else to set up. The easiest way is to tell Claude Code:

> Install the skill from https://github.com/vlkator/maly-vlcek-hacker: copy its folder skills/maly-vlcek-hacker to ~/.claude/skills/maly-vlcek-hacker. Then show me the welcome from its SKILL.md.

Or paste this into a terminal on a Mac:

```
mkdir -p ~/.claude/skills && curl -fL https://github.com/vlkator/maly-vlcek-hacker/releases/latest/download/maly-vlcek-hacker.zip -o /tmp/maly-vlcek-hacker.zip && unzip -o /tmp/maly-vlcek-hacker.zip -d ~/.claude/skills
```

Or by hand: download [maly-vlcek-hacker.zip](https://github.com/vlkator/maly-vlcek-hacker/releases/latest/download/maly-vlcek-hacker.zip) and unpack the folder `maly-vlcek-hacker` into `~/.claude/skills/` (on Windows `%USERPROFILE%\.claude\skills\`).

It does not work in the Claude chat on the web or phone: that runs elsewhere and cannot see your network.

Then just tell Claude:

| Say | What happens |
|---|---|
| **Start game** | The game opens in your browser |
| **Demo** | The game on a made-up network, nothing is sent |
| **Results** | Claude explains the last test |
| **Help**, or `/maly-vlcek-hacker` | Shows this overview and the story of the game |
| **Uninstall** | Claude deletes the game, and your saved results if you want |

If Claude does not know the skill right after installing, start a new session. To remove it by hand, delete `~/.claude/skills/maly-vlcek-hacker` and, for the results, `~/.maly-vlcek-hacker`.

#### Without Claude

Double-click `Start-Mac.command` or `Start-Windows.bat`, or use a terminal:

```
python3 skills/maly-vlcek-hacker/scripts/vlcek_hacker.py          # your network
python3 skills/maly-vlcek-hacker/scripts/vlcek_hacker.py --demo   # made-up network, sends nothing
```

The first time, macOS or Windows may warn about a downloaded file from an unknown developer. The terminal command avoids that on a Mac. On Windows, use `py` instead of `python3`.

### What it checks

| Target | Checks |
|---|---|
| Wi-Fi | Encryption type: open, WEP, WPA, WPA2 or WPA3 |
| Router | Up to 45 checks: Telnet, FTP, SSH, SMB, remote desktops, databases, proxies, ports abused by botnets, TR-069, admin pages, UPnP, ports opened to the internet through UPnP |
| Devices | Who is connected, and 20 or 40 common ports on each |

### What it never does

- Guess passwords, run exploits, capture traffic or change settings
- Touch public addresses or anything outside your own local network (at most 254 addresses)
- Send results anywhere itself. Your computer only asks its usual DNS server for the names of local devices. The report stays in `~/.maly-vlcek-hacker/` on your computer. If you ask Claude to explain it, Claude reads it, including device names and local addresses.

### Limits

The full game has been played on macOS. On Windows only the automated tests have run so far; [tell us](https://github.com/vlkator/maly-vlcek-hacker/issues) how it goes, but do not post your report or addresses.

An open port is a door worth checking, not proof of a vulnerability. The test runs from inside your network on selected ports, so a good score does not guarantee safety. Sleeping devices can be missed.

**Only test networks you own or have permission to test.** Scanning other people's networks may be illegal.

### How this game came to be

One night around three, as I was leaving my colleague Claude to go to sleep, one more thought hit me: could he test my Wi-Fi as a game? So I climbed back out of bed and by four I had written down the basics of the idea. During the day I polished it and launched it. The idea is mine, but the work is mostly my colleague Claude's.

### Development

```
python3 -m unittest discover tests
python3 tools/build_demo.py    # rebuilds docs/demo.html, a demo that needs no server
python3 tools/build_zip.py     # builds dist/maly-vlcek-hacker.zip for a release
```

---

Neoficiální komunitní projekt bez vazby na Anthropic, licence MIT. · An unofficial community project, not affiliated with Anthropic. MIT license.
