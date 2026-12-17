# Novità del fork al3cor

Una sezione per versione, la più recente in alto. Il titolo `## vX.Y.Z.N` deve coincidere col tag: il workflow di
release copia la sezione nella descrizione della release, che il Marketplace di Home Assistant mostra nella finestra
dell'aggiornamento. Scrivere cosa cambia per chi usa l'integrazione, in parole semplici.

## v2.0.5.7

### Corretto
- Dopo un'interruzione di corrente il citofono torna in Home Assistant da solo: prima, se Home Assistant ripartiva
  prima che internet fosse tornata, l'integrazione non si caricava fino al riavvio successivo.

## v2.0.5.6

### Migliorato
- Solo un cambiamento tecnico per i controlli automatici di GitHub. Nessuna differenza nell'uso.

## v2.0.5.5

Prima versione del fork, costruita sull'integrazione ufficiale e sul lavoro di fedem95 per la Classe 300 EOS.

### Novità
- Risposta alle chiamate del posto esterno dalla scheda, anche con il telefono, sulla Classe 300 EOS.
- Interruttori per la segreteria e per il messaggio di benvenuto del citofono.
- Il citofono si presenta col suo nome commerciale (per esempio "Classe 300 EOS") invece del solo codice.
- Tutti i testi e i nomi delle entità tradotti in 15 lingue, compresi errori e servizi.

### Corretto
- Nelle case con una telecamera Netatmo, l'integrazione scambiava la telecamera per il citofono e le chiamate non
  funzionavano.
- L'ultimo evento del citofono non mostra più persone o veicoli visti da un'altra telecamera della casa.
- "Ultimo avvio del bridge" non cambia più a ogni lettura, riempiendo il registro attività.
- Le foto delle chiamate sono salvate in un formato JPEG standard, leggibile ovunque.
- Non compare più l'errore "Unable to remove unknown job listener" al riavvio (correzione di fabioscarparo).
- Non disturbare e modalità studio letti ogni 10 minuti invece che ogni 30 secondi, per non superare i limiti del cloud
  Netatmo (correzione di Francesco Pizzo).
- Avvio più pulito: niente più avviso di "chiamata bloccante" nel registro di Home Assistant.
