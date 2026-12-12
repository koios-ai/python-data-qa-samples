# Python-Fix: Excel-CSV-Import

Ein kleines Python-Skript summiert Ausgaben pro Monat und Kategorie aus
Excel-CSV-Dateien. Mit Dateien aus deutschem Excel stürzte es ab (BOM,
Windows-1252, Semikolon) oder lieferte ohne Warnung falsche Zahlen: Beträge
mit Dezimalkomma wie „89,90“ wurden stillschweigend übersprungen, die Summe
war um 3.177,25 EUR zu niedrig, und „03.04.2026“ landete im März. Die
korrigierte Version erkennt Kodierung und Trennzeichen, rechnet mit `Decimal`,
lehnt mehrdeutige Werte wie „1.500“ ab und meldet jede fehlerhafte Zeile mit
Zeilennummer und Exit-Code 1. Jeder Fehler ist mit einer eigenen Testdatei
und einem Regressionstest belegt.

Die vollständige Beschreibung auf Englisch steht in [README.md](README.md).

---
Self-directed sample on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
