# WoT Player Reports

**World of Tanks EU 2.4.2.2 · Windows x64 · v1.0.9**

https://github.com/user-attachments/assets/92270535-f10d-4c73-9ec0-b79284ed6d91

**[Watch the mod in action on YouTube / Zobacz mod w akcji na YouTube](https://www.youtube.com/watch?v=KNdEtRlQLS8)**

[Installation / Instalacja](INSTALL.md) · [Building from source](#building-from-source) · [Windows helper review](WGMODS_REVIEW.md) · [Third-party notices](THIRD_PARTY.md)

An unofficial World of Tanks mod for preparing Player Support tickets about suspected intentional drowning, deliberate crashes, pushing and blocking. It matches the replay and lets you review the report in the garage. Each submission needs your confirmation.

**Players:** Use `WoT-Player-Reports-v1.0.9.zip` from the [latest release](https://github.com/Ursus50/wot-player-reports/releases/latest). GitHub’s **Code → Download ZIP** contains source files only. The companion uses your supported default Chromium browser or falls back to Microsoft Edge if installed. You can keep Firefox as your default. No separate Python installation is needed.

## EU Player Support

Choose **Mod settings → Mod language**. The report form and My Tickets use Czech, English, French, German, Hungarian, Italian, Polish, Russian, Spanish, Turkish or Ukrainian when selected. The other 13 mod languages open the English portal. The draft stays in your selected language. Custom templates and manual edits are preserved.

## Building from source

For **WGMods review of v1.0.9**, start with [the Windows helper guide](WGMODS_REVIEW.md). It links to the exact source revision and explains sign-in, session retention, replay upload and approval. It includes a helper-only build and a [verifier](review/verify_helper.py) for comparing the result with a submitted ZIP. Python 2.7 is only needed for the game client.

For a full development build, use a fresh checkout on Windows x64 and CPython 3.14.11. Replace the last path with your Python 2.7 compiler. Run from the repository root in PowerShell.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --only-binary=:all: -r requirements.lock
.\.venv\Scripts\python.exe -B -m unittest -v test_reports
.\.venv\Scripts\python.exe build.py 'C:\path\to\Python27\python.exe'
```

The full build downloads and checks the game dependencies, packages the client and helper, then writes the mod, ZIP and checksum to `dist\`. The [review files](review/) are separate from the installed mod.

## Opis

Wersja 1.0.9 dla WoT EU 2.4.2.2 dodaje do menu gracza w bitwie i w statystykach drużyn podmenu **Zgłoś do WG** z opcjami celowego utopienia, celowego rozbicia oraz wypychania i blokowania pojazdu. Obsługiwane tryby to Bitwy losowe i Linia frontu. Mod dopasowuje powtórkę do bitwy i gracza. Otwiera w grze formularz z platformą, nickiem, datą, czasem i opisem zawierającym nazwę pojazdu. Po kliknięciu **Wyślij zgłoszenie** przekazuje poprawione dane i powtórkę do formularza Wsparcia Gracza w przeglądarce działającej w tle. Gdy Wargaming potwierdzi przyjęcie zgłoszenia, gra pokaże krótkie powiadomienie w prawym dolnym rogu.

Przy zapamiętanej sesji mod otwiera formularz Wsparcia w tle, gdy sprawdzasz szkic. Przycisk **Wyślij zgłoszenie** rozpoczyna wysyłkę od razu.

Mod oferuje 24 europejskie wersje językowe. Domyślnym językiem jest angielski. Możesz go zmienić w **Mod settings → Mod language** (po polsku **Ustawienia moda → Język moda**). Wybór działa niezależnie od języka klienta WoT i jest zapamiętywany na komputerze. Tłumaczenia menu, okien, powiadomień i domyślnego opisu w formularzu są w katalogu `locales/`.

W **Ustawieniach moda** możesz edytować opisy utopienia, rozbicia i wypychania oraz wstawiać do nich pola {player}, {vehicle}, {map} i {time}. Możesz też podawać czas z licznika w bitwach losowych albo włączyć automatyczne szkice po utopieniu artylerii. Automatyczny szkic otwiera się w garażu i wymaga kliknięcia **Wyślij zgłoszenie**.

Formularz WG i historia zgłoszeń obsługują 11 języków portalu. Jeśli WG nie obsługuje wybranego języka moda, helper otworzy angielski formularz. Treść szkicu pozostanie w wybranym języku. Własne szablony nie są automatycznie tłumaczone.

## Instalacja

Do gry pobierz `WoT-Player-Reports-v1.0.9.zip` z sekcji **Releases**. Opcja **Code → Download ZIP** pobiera tylko źródła.

Zamknij grę. Skopiuj folder `mods` z ZIP-a do katalogu WoT, w którym jest `version.xml`, i połącz go z istniejącym folderem `mods`. Paczka zawiera gotowy program i potrzebne biblioteki. Wymaga 64-bitowego Windows oraz zainstalowanego Microsoft Edge lub obsługiwanej domyślnej przeglądarki opartej na Chromium. Nie musisz instalować Pythona. Przy aktualizacji przenieś starszy plik `wot.player_reports_*.wotmod` lub `wot.drowning_report_*.wotmod` oraz poprzedni folder `mods\configs\wot.player_reports\companion` poza katalog gry. Szczegóły są w [INSTALL.md](INSTALL.md).

## Pierwsze uruchomienie

1. Włącz w WoT zapisywanie wszystkich powtórek.
2. Przy pierwszym uruchomieniu mod pokaże **O modzie** z instrukcją i linkiem **Moje zgłoszenia**. Jeśli sesja jest niezapisana, po zamknięciu informacji pojawi się okno logowania. Wybierz, czy włączyć **Zapamiętaj mnie**, a następnie zaloguj się na stronie Wargaming przez **Zaloguj się w przeglądarce**.
3. Po sprawdzeniu, że sesja otwiera formularz Wsparcia w tle, mod zachowa ją według wybranej opcji i pokaże powiadomienie w grze.
4. W wynikach bitwy wybierz **Zgłoś do WG** i rodzaj naruszenia. Nick wynika z wyboru gracza, a datę mod oblicza z nagrania i czasu zdarzenia. Aby zmienić gracza, otwórz nowy szkic. W przypadku wypychania i blokowania sprawdź powtórkę i wpisz czas zgodnie z podpisem pola. Domyślny opis pozostaje edytowalny.

Użyj tego samego konta w grze i we Wsparciu Wargaming. Mod porównuje identyfikator konta z autorem powtórki i przed dodaniem załącznika sprawdza konto zalogowane we Wsparciu.

W trakcie bitwy kliknij prawym przyciskiem gracza na liście drużyny i wybierz powód w podmenu **Zgłoś do WG**. Przy wypychaniu i blokowaniu mod podpowiada czas równy momentowi kliknięcia minus 15 sekund, licząc od początku bitwy. Zdarzenie trafia do lokalnej kolejki przypisanej do konta WoT. Po ręcznym wyborze na czacie bitwy zobaczysz prywatne potwierdzenie z nickiem gracza. Wiadomość widzisz tylko Ty. Zgłoszenie wymaga jeszcze zatwierdzenia w garażu. Formularz pojawi się w garażu. Jeśli dane gracza są niepełne, mod może zaczekać na wyniki. Powtórkę zapisaną przy wcześniejszym wyjściu można dołączyć po jednoznacznym dopasowaniu i ustaleniu czasu zdarzenia. W Linii frontu czas utopienia zgłaszanego z wyników uzupełnij z powtórki, ponieważ pojedynczy pojazd może wjechać do bitwy po jej rozpoczęciu.

Jeśli sesja wygaśnie, mod otworzy ponownie szkic i zaproponuje logowanie. Po zalogowaniu sprawdź szkic i ponownie wybierz **Wyślij zgłoszenie**. Sesją zarządzasz przez **Listę modyfikacji → WoT Player Reports** w prawym dolnym rogu garażu lub przyciskiem **Konto Wargaming** w formularzu. Pozycja w garażu korzysta z zainstalowanej listy modyfikacji Poliroid. Informacje możesz ponownie otworzyć przyciskiem **O modzie** w oknie zarządzania.

## Oczekujące zgłoszenia z bitwy

Jeżeli gra wciąż zapisuje powtórkę, sprawdź zgłoszenie i wybierz **Wyślij po zapisaniu powtórki**. To jednorazowa zgoda na wysłanie tego szkicu w garażu po sprawdzeniu pełnego nagrania i wyników. Gdy dostępna jest dopasowana częściowa powtórka, możesz też wybrać wysłanie jej od razu. Jeśli pełne wyniki nie zostaną zapisane w powtórce, wysyłka odroczona nie nastąpi.

Zgoda i poprawiony opis pozostają w pamięci gry. Po wylogowaniu z moda, zmianie konta lub restarcie sprawdź szkic ponownie. Gdy nick z wyników różni się od wyświetlonego w bitwie, mod wymaga ponownego potwierdzenia. W przypadku niejednoznacznego dopasowania gracza mod wstrzymuje wysyłkę.

Po powrocie do garażu mod próbuje przygotować każde zgłoszenie niezależnie. Brak pliku dla jednej bitwy nie zatrzymuje innych. Gdy nagranie jest chwilowo niedostępne, mod ponawia sprawdzenie po 2, 10, 60, 300 i 900 sekundach od poprzedniej próby. Kolejną próbę uruchamia otrzymanie wyników danej bitwy lub ponowne uruchomienie gry. Mod nie pobiera brakujących powtórek z serwera. Włącz nagrywanie wszystkich bitew.

Mod szyfruje kolejkę przez Windows DPAPI w pliku `%LOCALAPPDATA%\WoTDrowningReport\pending-<ID konta>.json`. Zawiera ona identyfikatory konta, bitwy, gracza i pojazdu, powód, czas i dostępne dane dopasowania nagrania, w tym nick. Przy odczycie pomija wpisy starsze niż siedem dni. Nie przechowuje w kolejce nagrań, danych logowania ani ręcznych zmian w treści formularza. Po restarcie odtwarza szkic z powtórki. Anulowanie szkicu usuwa go z kolejki. Każda wysyłka wymaga ręcznego zatwierdzenia. Aby usunąć wszystkie oczekujące szkice danego konta, po zamknięciu gry usuń tylko odpowiedni plik pending i jego ewentualną kopię .previous.

## Sesja i pliki

„Zapisana sesja” oznacza, że przed wysyłką trzeba jeszcze potwierdzić zgodność kont. Wylogowanie usuwa lokalny dostęp moda. Sesję po stronie WG kontroluje Wargaming. Dane lokalne pozostają w profilu Windows do ich usunięcia. Indeks powtórek zawiera nazwy plików i identyfikatory bitew. Możesz usunąć plik replay-index-v1.json przy zamkniętej grze, a przy kolejnym zgłoszeniu odtworzy się automatycznie. Usuwanie plików historii kasuje też lokalną ochronę przed powtórzeniem tych zgłoszeń.

Przed załączeniem program sprawdza kopię nagrania i porównuje jej SHA-256 z powtórką wybraną przy tworzeniu szkicu. Jeśli plik się zmieni, otwórz nowy szkic.

Mod otwiera osobne, tymczasowe okno domyślnej przeglądarki, jeśli ją obsługuje (Chrome, Edge, Brave, Opera, Vivaldi lub Chromium). Jeśli masz ustawionego Firefoksa lub mod nie wykryje obsługiwanej przeglądarki domyślnej dla HTTPS, automatycznie użyje zainstalowanego Microsoft Edge. Ustawienia Windows pozostają bez zmian. Hasło i kod 2FA wpisujesz na stronie Wargaming.

- Z włączonym **Zapamiętaj mnie** sesja jest zaszyfrowana przez Windows DPAPI dla bieżącego użytkownika i zapisana w `%LOCALAPPDATA%\WoTDrowningReport\session.dpapi`.
- Odznaczenie opcji po zalogowaniu usuwa zapisaną kopię i zachowuje sesję w pamięci do zamknięcia gry. Ponowne zaznaczenie zapisuje ją bez ponownego logowania. Po błędzie sprawdź stan pola.
- **Wyloguj z moda** usuwa sesję używaną przez mod. Zalogowanie na stronie Wargaming w innych oknach pozostaje niezależne.

Mod zachowuje ciasteczka dla strony Wsparcia i logowania Wargaming. Pomija pamięć stron `localStorage` i `sessionStorage`. Zapis ze starszej wersji jest ograniczany przy odczycie, a przy kolejnym zapisie zostanie zastąpiony.

Historia i kolejka korzystają z DPAPI bieżącego użytkownika Windows. Przy odczycie mod szyfruje prawidłowe starsze wpisy danego konta. Starsza wersja moda nie odczyta zaszyfrowanych wpisów. Nazwy plików nadal zawierają identyfikatory. Preferencje, indeks powtórek i tymczasowe pliki otwartego szkicu pozostają jawne. Program działający z Twoimi uprawnieniami Windows może odczytać dane chronione DPAPI.

Jeśli wynik wysyłki jest nieznany, sprawdź **Moje zgłoszenia** w portalu. Lokalny znacznik próby jest w `%LOCALAPPDATA%\WoTDrowningReport`.

Po ręcznym otwarciu okna zarządzania w garażu mod jednorazowo wczytuje historię w tle. Zmiany zakładek i stron korzystają z danych w pamięci. Po potwierdzeniu zgłoszenia mod odświeża otwarte okno lub wczyta aktualną listę przy następnym otwarciu. Wejście do bitwy, zmiana konta i wylogowanie z moda usuwają tę kopię z pamięci.

Zakładka **Historia zgłoszeń** pokazuje lokalną listę zgłoszeń potwierdzonych przez Wargaming dla bieżącego konta WoT. Lista zawiera datę wysłania, nick, pojazd zgłaszanego gracza, powód i mapę. Link jest dostępny, gdy portal podał numer zgłoszenia przy wysyłce. Historia pokazuje po 5 wpisów na stronę. Strzałki pod listą przełączają strony. Obejmuje wysyłki od aktualizacji, która dodała zakładkę. Starsze zgłoszenia znajdziesz w **Moje zgłoszenia** w portalu Wsparcia Gracza.

Kliknij podświetlony wiersz, aby otworzyć zgłoszenie na stronie WG. Mod użyje bieżącej sesji tymczasowej lub zapamiętanej w osobnym oknie przeglądarki. Sprawdzi konto przed pokazaniem treści. Jeśli sesji brakuje, weryfikacja się nie powiedzie lub otwarcie potrwa ponad 5 sekund, mod otworzy zwykły link w domyślnej przeglądarce. Jej profil zachowuje własne logowanie. Otwarcie innego zgłoszenia, wylogowanie z moda lub zamknięcie gry zamyka osobne okno. Przedtem zapisz ewentualny komentarz.

## Struktura projektu

- `mod_drowning_report.py` obsługuje menu gry i uruchamia program pomocniczy z `mods\configs\wot.player_reports\companion` w katalogu gry.
- `replay.py` odczytuje kompletne powtórki. Wychodząc z bitwy wcześniej, możesz dostać plik bez końcowych wyników.
- `ReportForm.html` i `ReportForm.js` tworzą edytowalne okno Gameface w kliencie gry.
- `companion.py` obsługuje lokalną historię i kolejkę bez ładowania biblioteki Playwright.
- `report.py` przygotowuje dane i obsługuje formularz Wargaming w jednym z 11 języków w tle. Wynik wysyłki pojawia się w powiadomieniach WoT.
- `session.py` szyfruje lokalne dane przez Windows DPAPI.
- `dist\WoT-Player-Reports-v1.0.9.zip` zawiera gotowy folder `mods` i instrukcję instalacji.

Obok ZIP-a powstaje plik z końcówką `.zip.sha256`. Aby sprawdzić integralność pobranego pliku, porównaj pierwszy ciąg znaków z wynikiem polecenia `Get-FileHash .\dist\WoT-Player-Reports-v1.0.9.zip -Algorithm SHA256`. Suma kontrolna nie potwierdza tożsamości wydawcy.

## Odtworzenie środowiska i budowanie

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --only-binary=:all: -r requirements.lock
.\.venv\Scripts\python.exe -B -m unittest -v test_reports
.\.venv\Scripts\python.exe build.py 'C:\path\to\Python27\python.exe'
```

Zależności i ich licencje opisuje [THIRD_PARTY.md](THIRD_PARTY.md).

Wydanie 1.0.9 zbudowano z 64-bitowym Pythonem 3.14.11 dla Windows. Kompilator Python 2.7 tworzy paczkę klienta WoT, a PyInstaller pakuje program pomocniczy wraz ze środowiskiem Python 3. Skrypt pobiera oficjalne wydania zależności do gry i weryfikuje ich sumy SHA-256.

Po aktualizacji WoT sprawdź wersję w `version.xml` i kompatybilność moda z nowym klientem przed wydaniem kolejnej paczki. Po uruchomieniu gry wpis `[WoT Player Reports] Battle and post-battle menu hooks installed` w `game.log` potwierdza podpięcie menu.
