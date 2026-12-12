# Python-Fix: API-Paginierung

Ein Exportskript holte Bestellungen aus einer API mit Cursor-Paginierung und
schrieb ohne Fehlermeldung nur 100 von 250 Bestellungen in die CSV-Datei.
Ursache: Das Skript hielt eine kurze Seite für die letzte Seite, die API
liefert seit einem Update aber höchstens 100 Zeilen pro Seite. Die Korrektur
folgt dem `next_cursor` bis zum Ende, lehnt fehlerhafte Antworten ab, erkennt
Cursor-Schleifen und wiederholt vorübergehende Fehler. 48 Tests laufen offline
gegen eine simulierte API, darunter ein Regressionstest, der den Fehler mit
der Originalversion nachstellt. Alle Daten sind synthetisch.

Die vollständige Beschreibung auf Englisch steht in [README.md](README.md).

---
Self-directed sample on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
