# Geprüfte Kurzprofile aus Firmenwebsites

Das Modul liest Startseite und Über-uns-Seite und erstellt je Firma ein kurzes,
strukturiertes Profil. Das Sprachmodell schlägt Fakten nur vor. Danach sucht der Code den
belegenden Satz auf der Seite und verwirft alles, was nicht belegt ist. Seiten, die
JavaScript brauchen, öffnet ein Headless-Browser. Defekte Seiten werden übersprungen. Im
Demo-Lauf mit sechs erfundenen Firmen blieben 10 Fakten mit Originalsatz erhalten, 5 wurden
verworfen. Die Modellantworten im Beispiel sind von Hand geschrieben, es wurde kein echtes
Sprachmodell aufgerufen.

Die vollständige Beschreibung auf Englisch steht in [README.md](README.md).

---
Self-directed sample on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
