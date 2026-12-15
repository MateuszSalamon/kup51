# Raport KUP50

Generator korzysta wyłącznie z lokalnych repozytoriów Git. Przed uruchomieniem
można skonfigurować lokalną listę wartości, których nie wolno umieścić w
raporcie, patchach, baseline ani nazwach plików wynikowych:

1. Jeśli lokalny plik `.kup50-secrets.json` jeszcze nie istnieje, skopiuj
   `kup50-secrets.example.json` do `.kup50-secrets.json`.
2. Wypełnij `blocked_values` rzeczywistymi wartościami wymagającymi ochrony.
   Są one dopasowywane dosłownie; różnice, podział wartości lub jej zakodowane
   warianty nie są wykrywane.
3. Ogranicz dostęp do konfiguracji: `chmod 600 .kup50-secrets.json`.
4. Sprawdź ignorowanie pliku: `git check-ignore -v .kup50-secrets.json`.
   Reguła ignoruje go w repozytorium. **Nigdy nie używaj**
   `git add -f .kup50-secrets.json`.

Konfiguracja jest opcjonalna. Nieprawidłowy lub nieczytelny plik zatrzymuje
generowanie. Wykrycie wartości na liście blokowanych zatrzymuje publikację
wyników; generator nie redaguje ani nie zmienia treści commitów i diffów.
Wcześniejsze pliki wynikowe nie są audytowane ani usuwane.

Pamiętaj, że patch zawiera treść zmian i może ujawnić informacje poufne nawet
bez wartości z listy blokowanych. Przejrzyj wygenerowane pliki przed ich
udostępnieniem. Jeśli poufna wartość trafiła do wcześniejszego commita,
unieważnij lub obróć dane uwierzytelniające oraz osobno usuń je z historii,
jeśli to konieczne.
