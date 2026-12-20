# Kameraklipp – så startar du

Kameraklipp (Auto Pilot) är ett litet program på din Mac. Det lyssnar på ljud och ber Bitfocus Companion trycka på en knapp. Companion byter kamera i mixern. Själva programmet pratar aldrig med mixern.

Webbsidan är fjärrkontrollen. Du öppnar den på Macen eller på en iPad i samma nät.

Version 1.0.2 startas från Terminal. Det finns ingen åtkomstkod och inget startfönster.

## 1. Installera Python

1. Öppna [python.org/downloads](https://www.python.org/downloads/).
2. Hämta Python **3.12 eller nyare** för macOS (fungerar på Apple Silicon).
3. Kör installationsprogrammet. Låt det lägga till Python.

Använd inte den gamla Python som följde med äldre macOS.

## 2. Första starten

1. Lägg mappen där du vill ha den, till exempel i Dokument.
2. Dubbelklicka på `Starta.command`. Efter första starten kan du också öppna Terminal och skriva `Jubal`.
3. Terminal öppnas. Första gången skapas en verktygslåda och tilläggen hämtas. Det kräver nätverk och kan ta en stund. Du behöver inte skriva något. Om verktygslådan blev halvklar (till exempel att nätverket dog mitt i) försöker nästa start hämta tilläggen igen. Står det ett fel i Terminal väntar fönstret på att du trycker retur, så texten hinner läsas. Första gången, och om programmappen har flyttats, läggs kommandot `Jubal` till. Öppna då ett nytt terminalfönster innan du skriver `Jubal`.
4. Om macOS säger att filen inte kan öppnas: högerklicka på `Starta.command`, välj Öppna, och bekräfta.
5. Om du fick programmet som en zip-fil och dubbelklick inte öppnar Terminal alls, kan filen ha tappat sin körbarhet när den packades upp. Öppna Terminal, gå till mappen och skriv `chmod +x Starta.command`. Dubbelklicka sedan igen.

När programmet är igång skriver Terminal länkarna:

- en för den här Macen, `http://localhost:8080`
- en för iPaden, med Macens sifferadress i nätverket
- ett namn som slutar på `.local`, till exempel `http://din-mac.local:8080`. Det kan fungera på iPaden även om sifferadressen ändras efter en omstart. Det är inte säkert att iPadens Safari hittar `.local`-namnet, så QR-koden använder sifferadressen.

QR-koden för iPad-länken visas på webbsidan, inte i Terminal. Öppna sidan på Macen och skanna koden med iPaden.

Stäng inte Terminal-fönstret. Då stannar programmet. Att stänga webbläsaren eller iPaden gör ingenting med programmet.

## 3. Ljudkälla, med BlackHole som exempel

Appen behöver en ljudingång. Vilken källa du använder väljer du på webbsidan, under kugghjulet.

BlackHole 2ch är en gratis virtuell ljudkabel på Macen. Den är ett vanligt val när Logic ska skicka ljud till Kameraklipp:

1. Installera BlackHole 2ch från tillverkarens sida (Existential Audio).
2. I Kameraklipp: kugghjulet → **Uppdatera** vid ljudkälla → välj **BlackHole 2ch**.
3. Välj **en** kanal, till exempel Kanal 1. I version 1.0 kan du bara välja en kanal.
4. Spara inställningar.

Hur ljudet leds inuti Logic (till exempel Multi-Output) ställer du in i Logic, inte i Kameraklipp.

Första gången macOS frågar om Terminal får använda mikrofonen: svara Tillåt. Frågan gäller även BlackHole. Om iPaden inte når sidan kan macOS fråga om Python får ta emot anslutningar. Svara Tillåt.

Andra källor, till exempel Macens mikrofon, ett Scarlett-kort eller ett mixerbord via USB, syns i samma lista när de är inkopplade. Tryck **Uppdatera** om du precis kopplat in något.

## 4. Companion

Companion ska köra på samma Mac. Standard är adressen `127.0.0.1` och port `8000`.

Kontrollera i Companion att HTTP API är på (Settings → Protocols → HTTP API).

För varje kamera skriver du knappens plats som **sida / rad / kolumn**, samma siffror som i Companion. Appen ändrar inte siffrorna. En rad och en kolumn börjar ofta på 0, sidan på 1. Vad knappen gör (rakt klipp eller mjuk övergång) ställer du in på knappen i Companion.

**Testa anslutning** provar att Companion svarar. Den trycker inte på någon knapp.

## 5. Så använder du kontrollrummet

Programmet startar alltid **av** och i **Repetition**.

- **Repetition** räknar ut klippen och skriver dem i klipploggen. Ingenting skickas till Companion. Prova alltid här först.
- **Live** trycker på knapparna. Bytet sker i sändningen. Du måste bekräfta bytet till Live.
- **Starta autopilot** sätter igång klippen. **Stoppa autopilot** gör att appen slutar trycka, så att du kan ta över på mixern själv.
- Klippen kommer med 8–25 sekunders mellanrum som grund. Mellanrummet blir kortare bara när musiken stiger över de senaste 15 sekunderna. En jämn nivå, vare sig den är svag eller stark, använder hela intervallet. Ungefär 6 dB över den senaste nivån ger det kortaste mellanrummet. Tröskeln ställer du in själv. Om ingen volymtopp kommer kan klippet dröja ungefär 2 sekunder längre än det längsta intervallet. Då står det "på tid" i loggen.
- Nivåmätaren visar ljudet i dBFS och följer musiken flera gånger i sekunden. Grönt är under −18, gult mellan −18 och −6, rött över −6. Bredvid den visar **Toppar** samma nivå, och var motorn lägger tröskeln, med egen skala och lampa. Under **Tröskel** står hur många dB över medel en topp måste nå. Dra i reglaget: texten och det vita strecket följer med direkt. Vänster är 1,6 dB och mest känsligt. Höger är 8,0 dB och kräver större toppar. Lägre värde = känsligare, högre värde = kräver större toppar. Klicka på QR-koden om du vill förstora den för iPaden. Tröskeln följer precis de senaste 15 sekunderna, inte äldre musik: en stark passage är bortglömd efter 15 sekunder. I en svag sång ligger tröskeln lägre, i en stark högre. Brus och väsning räknas inte som musik. Innan de 15 sekunderna har fyllts med musik används det äldre, fasta golvet, så att den första tonen efter en tystnad inte räknas som en topp. Lampan blinkar när motorn hör en topp, även när autopiloten är av, så du kan prova tröskeln först.
- Taktslag och knappen Återgå till volymtoppar syns, men de är avstängda. De kommer i version 1.1.
- Signallampan är grön när det finns ljud. Den blir orange när signalen varit helt noll i några sekunder (3 som standard), och röd med texten **Ingen signal** efter mer än en minut. Appen fortsätter att klippa, och varningsraden säger till om du behöver kolla ljudet.
- Om Companion inte svarar visas det i varningsraden och i loggen. Ett misslyckat klipp görs inte om. Efter två missar i rad stängs autopiloten av.

Prova inte Live under en riktig sändning. Prova först i Repetition, sedan i Live när mixern inte sänder.

## 6. Prova med en ljudfil, utan din utrustning

I mappen `testljud` finns `exempel.wav`, ett konstgjort prov (inte en inspelning från en gudstjänst).

Första gången, efter att `Starta.command` har skapat verktygslådan, kan du i Terminal skriva, från programmappen:

```bash
.venv/bin/python -m kameraklipp --wav testljud/exempel.wav --mock-companion
```

`--mock-companion` är en låtsas-Companion. Inget går till din riktiga Companion och inget går till mixern.

Öppna länken som Terminal skriver. Lämna läget på Repetition. Tryck **Starta autopilot**. Filen spelas från början, en gång. Klipploggen fylls med rader som "hade klippt till kamera …". När du är nöjd kan du byta till Live. Då står det "klipp till kamera …" och låtsas-Companion tar emot trycken. Fortfarande inget till mixern. Vill du höra filen igen startar du kommandot på nytt.

## 7. Avsluta

Tryck på den röda avstängningsknappen bredvid **Repetition | Live**, och bekräfta **Stäng av**. Du kan också trycka Ctrl+C i Terminal. Om läget är Live frågar Terminal först. Kameran som ligger på Program i mixern ligger kvar. Appen skickar inget mer.

## 8. Var saker sparas

Inställningarna sparas på din Mac, inte i programmappen:

- macOS: `~/Library/Application Support/Kameraklipp/installningar.json`
- Logg, en fil per dag: `~/Library/Logs/Kameraklipp/`

Loggen har varje klipp (kamera, tid sedan förra klippet, orsak) och varje fel.
