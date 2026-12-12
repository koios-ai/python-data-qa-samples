# Excel: Zusammenführen und Abgleichen

Das Skript führt drei Monatsexporte (Shop-Bestellungen, Zahlungen, CRM-Kunden) nach festen
Regeln zu einer Excel-Arbeitsmappe zusammen. Im Beispiel wurden 200 Bestellungen und 210
Zahlungszeilen abgeglichen; 9 Ausnahmen bleiben zur Entscheidung durch eine Person. Bestellnummern
in verschiedenen Schreibweisen werden vereinheitlicht, doppelte CRM-Einträge zusammengeführt,
und nichts wird geschätzt: Was keine Regel abdeckt, steht mit Begründung im Blatt
`exceptions`. Alle Beträge sind centgenau, und jede Bestell- und Transaktionsnummer erscheint im Ergebnis
genau so oft wie in den Eingabedateien. Nächsten
Monat genügt derselbe Befehl mit den neuen Dateien.

Die vollständige Beschreibung auf Englisch steht in [README.md](README.md).

---
Self-directed sample on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
