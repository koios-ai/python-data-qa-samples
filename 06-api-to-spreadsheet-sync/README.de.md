# Von der API in die Tabelle: täglicher Sync

Das Skript holt jeden Morgen neue und geänderte Tickets aus einer REST-JSON-API und
schreibt sie ohne Duplikate in eine Excel-Arbeitsmappe, inklusive Tagesübersicht nach
Status und Priorität. Es blättert durch alle Seiten, wiederholt Anfragen bei HTTP 429
und 5xx mit Wartezeit, und es speichert die Mappe atomar, damit ein Absturz keine Datei
beschädigt. Im Demo-Lauf kamen am ersten Tag 120 Tickets, am zweiten 8 neue und 3
geänderte Tickets hinzu, mit 0 doppelten Zeilen. Der API-Token steht nie in der
Konfigurationsdatei, sondern nur in einer Umgebungsvariable. Die Einrichtung als
täglicher Task unter Windows und per cron steht in `SCHEDULING.md`.

Die vollständige Beschreibung auf Englisch steht in [README.md](README.md).

---
Self-directed sample on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
