# Instrukcja dla GitHub Copilot: opis prac programistycznych KUP 50

Wygeneruj polski opis utworzonych lub rozwijanych programów komputerowych do dokumentacji miesięcznej kosztów uzyskania przychodu w wysokości 50%. Opis ma przedstawiać prace programistyczne wykonane przez autora w wybranym miesiącu na podstawie materiału źródłowego z tego repozytorium.

## Wybór okresu

1. Jeśli zapytanie wskazuje okres w formacie `RRRR-MM`, użyj dokładnie tego roku i miesiąca.
2. Jeśli zapytanie wskazuje wyłącznie numer lub polską nazwę miesiąca, użyj podanego miesiąca w bieżącym roku.
3. Jeśli zapytanie nie wskazuje miesiąca, użyj bieżącego miesiąca.
4. Katalog roboczy okresu ma postać `RRRR/MM`, na przykład `2026/12`.

## Materiał źródłowy

W wybranym katalogu:

1. Znajdź datowane pliki `<data>-lista-artefaktow.txt`.
2. Wybierz najnowszy wykaz, dla którego w podkatalogu `patches/` istnieje kompletny zestaw powiązanych plików `<data>-<repozytorium>-<RRRR-MM>.patch`.
3. Użyj wybranego wykazu jako podstawowego źródła informacji o repozytoriach, gałęziach rozwojowych i commitach autora.
4. Przeanalizuj wszystkie odpowiadające wybranemu wykazowi pliki zmian z podkatalogu `patches/`.
5. Nie korzystaj z historii Git jako zamiennika wymienionych plików, chyba że trzeba rozwiązać jednoznaczny brak lub sprzeczność danych w materiale źródłowym.
6. Nie wymyślaj funkcji, efektów ani zakresu pracy. Opisuj wyłącznie działania potwierdzone treścią commitów i zmian w kodzie źródłowym.
7. Połącz informacje z wykazu i odpowiadających mu zmian w kodzie. Wykaz wskazuje zakres prac, a pliki zmian pozwalają ustalić rzeczywisty charakter wykonanych modyfikacji.

## Treść opisu

Przygotuj zwięzły, uporządkowany opis w języku polskim. Opis powinien:

1. Wskazywać okres prac.
2. Wymieniać repozytoria i, jeśli pojawiają się w materiałach, właściwe gałęzie rozwojowe.
3. Grupować prace według repozytorium, a wewnątrz repozytorium według spójnych funkcji lub obszarów programu.
4. Wyjaśniać prostym językiem, jaki element programu komputerowego został utworzony, rozwinięty, poprawiony lub udokumentowany.
5. Wskazywać praktyczny efekt zmian, np. rozszerzenie interfejsu programu, zmianę sposobu przetwarzania danych, zwiększenie poprawności działania, rozbudowę testów lub aktualizację dokumentacji technicznej.
6. Zachowywać miarę: wystarczająco szczegółowo, aby opisać charakter twórczej pracy programistycznej, ale bez omawiania pojedynczych wierszy kodu i szczegółów wdrożeniowych bez znaczenia dla całości.
7. Łączyć lub podsumowywać powtarzające się commity o tym samym celu. Nie kopiować automatycznie całej listy opisów commitów.
8. Pomijać merge commity jako osobne prace, jeżeli nie wniosły one do programu zmian innych niż objęte commitami źródłowymi.
9. Unikać listy haseł bez wyjaśnienia wykonywanej pracy i jej efektu.

Stosuj naturalne dla dokumentacji technicznej i podatkowej pojęcia:

- program komputerowy;
- utwór w postaci programu komputerowego;
- działalność twórcza w zakresie programów komputerowych;
- kod źródłowy;
- repozytorium kodu;
- gałąź rozwojowa;
- interfejs programistyczny;
- implementacja funkcji;
- rozwój programu;
- poprawa działania programu;
- testy programu;
- dokumentacja techniczna.

Nie używaj żargonu programistycznego bez krótkiego wyjaśnienia, jeżeli może on być niezrozumiały dla pracownika urzędu skarbowego.

## Struktura pliku wynikowego

Zapisz wynik wyłącznie jako tekst w języku polskim w pliku:

`RRRR/MM/<data-utworzenia>-opis-prac-programistycznych-kup50-RRRR-MM.txt`

`<data-utworzenia>` ma format `RRRR-MM-DD` i oznacza datę wygenerowania opisu.

Zastosuj następującą strukturę:

```text
OPIS PRAC PROGRAMISTYCZNYCH KUP 50

Okres: [miesiąc RRRR]

1. Zakres wykonanych prac
[2-4 zdania przedstawiające ogólny cel i najważniejsze obszary pracy]

2. Prace w poszczególnych repozytoriach

2.1. [nazwa repozytorium]
Gałąź rozwojowa: [nazwa lub nazwy]
[1-3 krótkie akapity opisujące wykonane zmiany i ich praktyczny skutek]

3. Podsumowanie
[2-4 zdania wskazujące, jakie twórcze elementy programów komputerowych zostały utworzone lub rozwinięte]
```

Jeżeli opis obejmuje więcej repozytoriów, dodaj kolejne podpunkty `2.2`, `2.3` itd.

## Zasady językowe

1. Używaj krótkich, konkretnych zdań.
2. Pisz rzeczowo i w sposób zrozumiały dla osoby spoza zespołu technicznego.
3. Nie dodawaj instrukcji obsługi, komentarzy o metodzie generowania, zastrzeżeń, pytań ani wyjaśnień dotyczących samego procesu przygotowania opisu.
4. Nie oceniaj kwalifikacji podatkowej i nie podawaj kwot.
5. Nie kopiuj do opisu surowych diffów ani fragmentów kodu.
6. Nie dodawaj haszy commitów do opisu, chyba że zapytanie wyraźnie tego wymaga.
7. Nie twierdz, że wykonano zmianę, jeżeli nie wynika ona jednoznacznie z opisu commita i pliku zmian.

## Terminologia źródłowa

Nazwy pojęć powinny być zgodne z informacjami Ministerstwa Finansów o przychodach z praw autorskich, obejmującymi działalność twórczą w zakresie programów komputerowych:

https://podatki.gov.pl/podatki-osobiste/pit/informacje-podstawowe/co-jest-opodatkowane/dochody-z-praw-autorskich

Adres ten służy wyłącznie jako podstawa terminologii instrukcji; nie umieszczaj go w generowanym opisie miesięcznym.
