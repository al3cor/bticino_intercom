# Registro delle modifiche

Tutte le versioni di questo fork, la più recente in alto. Ogni versione elenca le modifiche in tre gruppi: **Novità**
(cose nuove), **Migliorato** (cose che c'erano e funzionano meglio) e **Corretto** (problemi risolti).

Il titolo di ogni versione (`## vX.Y.Z.N (GG/MM/AAAA)`) deve iniziare col nome del tag: alla pubblicazione la sua
sezione diventa la descrizione della release su GitHub, che il Marketplace di Home Assistant mostra nella finestra
dell'aggiornamento. Si scrive per chi usa l'integrazione, in parole semplici.

## v2.0.5.8 (24/12/2026)

### Migliorato
- La risposta alle chiamate della Classe 300 EOS funziona appena installata l'integrazione: non serve più estrarre un
  file dall'app Android né installare nulla a mano. La registrazione per ricevere gli squilli usa solo i dati pubblici
  dell'app, senza chiavi (scoperta di thekoma). Chi usava già il file può cancellarlo: la registrazione esistente
  resta valida.
- L'elenco dei dispositivi si scarica dal cloud Netatmo una volta l'ora invece che ogni 5 minuti: circa un quarto di
  chiamate in meno, per restare nel nuovo limite di Netatmo da marzo 2027 (dall'integrazione originale).

### Corretto
- Rispondendo a uno squillo, soprattutto dal telefono fuori casa, il collegamento poteva non riuscire: ora
  l'integrazione aspetta che il citofono abbia accettato la risposta prima di completarlo (correzione di fedem95).
- Se il citofono rifiuta la risposta, la scheda lo dice e si può riprovare.
- Meno email di Netatmo per un nuovo accesso all'account: quando Netatmo rifiuta la chiave temporanea, l'integrazione
  la rinnova e usa la password solo se il rinnovo non riesce. Inoltre fa un solo rinnovo alla volta.

## v2.0.5.7 (11/12/2026)

### Corretto
- Dopo un'interruzione di corrente il citofono torna in Home Assistant da solo: prima, se Home Assistant ripartiva
  prima che internet fosse tornata, l'integrazione non si caricava fino al riavvio successivo.

## v2.0.5.6 (10/12/2026)

### Migliorato
- Le release vengono costruite e verificate in automatico su GitHub. Nessuna differenza nell'uso dell'integrazione.

## v2.0.5.5 (10/12/2026)

Prima versione del fork, costruita sull'integrazione ufficiale e sul lavoro di fedem95 per la Classe 300 EOS.

### Novità
- Risposta alle chiamate del posto esterno dalla scheda, anche dal telefono, sulla Classe 300 EOS.
- Interruttori per la segreteria e per il messaggio di benvenuto del citofono.
- Il citofono si presenta col suo nome commerciale (per esempio "Classe 300 EOS") invece del solo codice.
- Tutti i testi e i nomi delle entità tradotti in 15 lingue, compresi errori e servizi.
- Modulo per segnalare un problema su GitHub.

### Migliorato
- Non disturbare e modalità studio letti ogni 10 minuti invece che ogni 30 secondi, per restare nei limiti del cloud
  Netatmo (da una proposta di Francesco Pizzo).
- Avvio più pulito: niente più avviso di "chiamata bloccante" nel registro di Home Assistant.

### Corretto
- Nelle case con una telecamera Netatmo l'integrazione scambiava la telecamera per il citofono e le chiamate non
  funzionavano.
- L'ultimo evento del citofono non mostra più persone o veicoli visti da un'altra telecamera della casa.
- "Ultimo avvio del bridge" non cambia più a ogni lettura, riempiendo il registro attività.
- Le foto delle chiamate sono salvate in un formato JPEG standard, leggibile ovunque.
- Non compare più l'errore "Unable to remove unknown job listener" al riavvio (da una proposta di fabioscarparo).
