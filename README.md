# Generateur d'offres

Application qui transforme une demande client en offre commerciale
francaise. Elle accepte du texte ou un PDF, extrait les besoins, retrouve des
offres precedentes, genere un brouillon structure, calcule les estimations et
exporte le resultat en PDF ou Word.

## Architecture

L'application React/FastAPI est l'unique interface prise en charge. Les
responsabilites sont separees ainsi:

```text
backend/    API FastAPI, persistance et regles du workflow
frontend/   interface React/TypeScript
database/   migrations Alembic + maps Oracle
data/       corpus brut, documents extraits et references metier
scripts/    commandes ponctuelles d'import et de maintenance
test/       tests du pipeline de generation et des exports
```

Le backend definit deja les roles `engineer`, `director` et `admin`, ainsi que
les etats `draft`, `submitted`, `changes_requested`, `rejected` et `approved`.
Le perimetre MVP, l'ordre d'implementation et les validations utilisateur sont
decrits dans `PROJECT_TODO.md`.

### Tester l'interface React locale

Copier les fichiers d'environnement (voir la section `Configuration` plus bas),
puis demarrer l'API dans un premier terminal:

```powershell
.\vstage\Scripts\python.exe -m uvicorn offer_api.main:app --reload `
  --reload-dir backend --reload-dir ai --reload-dir assets `
  --reload-include "*.png"
```

Lancer React dans un second terminal:

```powershell
Set-Location frontend
npm run dev
```

Ouvrir `http://localhost:5173`. Les comptes de test utilisent le mot de passe
defini lors du seed (`--password`):

- `engineer@example.com`
- `director@example.com`
- `admin@example.com`

### Parcours connecte

1. L'ingenieur arrive sur `Creer une offre`, colle la demande client et lance
   la generation. Le brouillon, la qualite et la premiere version sont stockes.
2. Il demande des modifications dans la zone de conversation. Chaque reponse
   ajoute une revision et mesure l'ecart avec la generation initiale.
3. Il soumet l'offre. Elle devient non modifiable et apparait dans la file du
   directeur.
4. Le directeur accepte, refuse ou demande des modifications. Un commentaire
   est obligatoire pour les deux dernieres decisions.
5. Une demande de modification rend l'offre a nouveau editable par
   l'ingenieur, qui peut la corriger et la soumettre une nouvelle fois.
6. L'administrateur ouvre `Corpus RAG`, charge une ancienne demande ou offre
   PDF, puis lance l'extraction. Le resultat est conserve dans Oracle pour
   les generations suivantes.

Le bouton rond place sur le bord du menu lateral masque ou affiche celui-ci.
Le tableau de bord reste accessible, mais n'est plus l'ecran d'accueil de
l'ingenieur.

Installation et test de l'application Python partagee:

```powershell
.\vstage\Scripts\python.exe -m pip install -e ".[dev]"
.\vstage\Scripts\python.exe -m pytest -q
.\vstage\Scripts\python.exe -m uvicorn offer_api.main:app --reload `
  --reload-dir backend --reload-dir ai --reload-dir assets `
  --reload-include "*.png"
```

Initialiser une instance Oracle deja demarree:

```powershell
.\vstage\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
.\vstage\Scripts\python.exe scripts\import_legacy_corpus.py
.\vstage\Scripts\python.exe -m offer_api.scripts.seed_users --password "your-secure-password" --reset-passwords
```

Ollama reste un service local separe et peut etre lance avec `ollama serve`.

Sauvegarde et restauration Oracle: [`docs/BACKUP_RESTORE.md`](docs/BACKUP_RESTORE.md).

## Fonctionnement

```text
Texte/PDF
  -> extraction et audit des besoins
  -> classification offre simple / cahier des charges
  -> recherche de precedents
  -> plan et sections structures
  -> estimation J/H depuis le catalogue
  -> calcul financier controle en DT
  -> validations automatiques
  -> revision, export et enregistrement
```

Ollama produit le texte structure. Python controle le format, les forfaits
J/H, le calcul financier, la devise, les validations et les exports.

## Prerequis

- Python 3.12
- Node.js 20 ou plus recent
- Docker et Docker Compose (pour Redis)
- Ollama
- LibreOffice (`soffice` dans le PATH ou configure dans `OFFER_APP_SOFFICE_COMMAND`)
- Poppler (`pdftoppm` pour la conversion PDF/OCR)
- Oracle Database 19c+ (avec convention de nommage à 3 lettres pour la production) ou PostgreSQL pour le développement local
- Jenkins (pour le deploiement CI/CD)

## Configuration

L'application utilise des fichiers d'environnement pour la configuration.
Des modeles sont fournis dans le depot ; il suffit de les copier et de les
adapter a votre environnement:

```powershell
# Fichiers a copier et a renseigner
copy .env.example .env
copy backend\.env.example backend\.env
copy frontend\.env.example frontend\.env
copy docker\.env.example docker\.env
```

**Les fichiers `.env` ne sont pas versionnes** (ils sont dans `.gitignore`).
Seuls les fichiers `.env.example` sont livres dans le depot.

### Fichiers d'environnement

| Fichier | Qui le lit | Contenu principal |
|---------|-----------|-------------------|
| `.env` | Racine du projet | Modeles Ollama (`OLLAMA_TEXT_MODEL`, etc.) |
| `backend/.env` | API FastAPI (pydantic-settings) | URL BDD, JWT secret, CORS, stockage, antivirus |
| `frontend/.env` | Vite (React) | `VITE_API_URL` — adresse de l'API pour le navigateur |
| `docker/.env` | Docker Compose | Credentials PostgreSQL et ports |

### Variable importante: `VITE_API_URL`

Le frontend a besoin de savoir ou se trouve l'API. Dans `frontend/.env`:

```dotenv
# Production — remplacer par l'URL reelle du serveur
VITE_API_URL=https://votre-domaine.com/api/v1
```

### Docker Compose (PostgreSQL + Redis)

Le fichier `docker/compose.yml` fournit PostgreSQL (avec pgvector) et Redis.
Les credentials sont lus depuis `docker/.env`:

```powershell
# Demarrer les services
docker compose -f docker\compose.yml up -d

# Verifier l'etat
docker compose -f docker\compose.yml ps

# Arreter
docker compose -f docker\compose.yml down
```

Modeles utilises par defaut:

```powershell
ollama pull qwen2.5:7b
ollama pull qwen2.5vl:7b
ollama pull qwen3-embedding:0.6b
```

Les noms peuvent etre modifies dans `.env`:

```dotenv
OLLAMA_TEXT_MODEL=qwen2.5:7b
OLLAMA_VISION_MODEL=qwen2.5vl:7b
OLLAMA_EMBEDDING_MODEL=qwen3-embedding:0.6b
```

## Installation

Sous Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

Puis copier et renseigner les fichiers d'environnement (voir `Configuration`):

```powershell
copy .env.example .env
copy backend\.env.example backend\.env
copy frontend\.env.example frontend\.env
copy docker\.env.example docker\.env
```

Poppler doit etre installe separement et accessible dans le `PATH` pour la
conversion des PDF scannes. Les PDF contenant deja du texte sont lus avec
`pdfplumber`.

## Demarrage

Demarrer les services Docker (PostgreSQL + Redis):

```powershell
docker compose -f docker\compose.yml up -d
```

Demarrer l'API depuis la racine:

```powershell
python -m uvicorn offer_api.main:app --reload
```

Puis demarrer React dans un second terminal:

```powershell
Set-Location frontend
npm install
npm run dev
```

Ouvrir `http://localhost:5173`. Dans l'interface:

1. Coller une demande ou deposer un PDF.
2. Choisir le format automatique, simple ou cahier des charges.
3. Generer puis verifier les avertissements.
4. Demander une modification si necessaire.
5. Exporter en PDF/DOCX ou accepter l'offre.

Les offres, demandes, revisions et decisions sont enregistrees dans la base.
Le corpus RAG utilise les documents de `knowledge_documents` comme source de
verite pendant la generation.

## Import du corpus historique

Les JSON de `data/processed/` constituent uniquement le corpus initial. Apres
les migrations, les importer dans PostgreSQL avec:

```powershell
python scripts/import_legacy_corpus.py
```

Les nouveaux PDF historiques sont ajoutes depuis l'ecran administrateur et
stockes directement dans PostgreSQL. `python -m ai.cli` reste un outil hors
ligne pour preparer exceptionnellement des fichiers JSON avant import.

Les PDF et DOCX heterogenes places sous `data/raw/` passent par une zone de
preuve separee. Un premier passage permet de verifier l'extraction sans rien
publier:

```powershell
python -m ai.cli data/raw --type auto --recursive --dry-run
```

Sans `--dry-run`, les candidats sont ecrits dans `data/evidence/` sous un nom
derive du hash du fichier. Ils restent invisibles pour la generation tant que
leur statut n'est pas `confirmed`. Les corrections sont conservees dans
`reviewed_payload`; la sortie originale du modele n'est jamais ecrasee. Apres
revue, `scripts/import_legacy_corpus.py` importe a la fois l'ancien corpus et
les preuves. Une nouvelle extraction du meme fichier conserve la decision de
revue existante.

## Structure

```text
.env.example            modeles d'environnement (a copier en .env)
ai/                     extraction, generation, RAG et exports
  generate.py           generation, revision et enregistrement
  extract.py            extraction et normalisation
  ingestion.py          lecture PDF et OCR local
  retrieval.py          selection des precedents
  offer_structure.py    schemas de generation et rendu Markdown
  pdf_export.py         export PDF
  word_export.py        export DOCX
  paths.py              chemins absolus des ressources du projet
backend/                API FastAPI et workflow multi-utilisateur
  .env.example          configuration backend (a copier en .env)
frontend/               interface React/TypeScript
  .env.example          configuration frontend (a copier en .env)
docker/                 services PostgreSQL et Redis
  compose.yml           Docker Compose
  .env.example          credentials Docker (a copier en .env)
categories.json          categories connues
data/reference/          catalogues J/H et taux
data/processed/          corpus JSON initial, importe dans PostgreSQL
data/raw/                PDF sources conserves pour provenance
data/logs/               journal des generations
test/                    tests de regression du package `ai`
```

## Estimations

La generation separe maintenant la decomposition technique de l'estimation:

1. Les objectifs de la demande sont transformes en activites executables liees
   aux exigences `R1`, `R2`, etc.
2. Les activites sont controlees avant tout chiffrage. Une instruction
   commerciale ou une simple copie de la demande est rejetee et regeneree.
3. Chaque activite validee recoit ensuite une estimation J/H distincte.

Le type de travail interne (`nature`) est libre et non affiche dans l'offre.
Il sert a organiser les activites sans les forcer dans une liste fixe de phases.

`data/reference/effort_jour_homme.csv` contient deux types de valeurs:

- Les lignes `Forfaits` sont des totaux fixes. Si le modele selectionne un
  forfait, Python remplace son estimation par la valeur du CSV.
- Les autres lignes sont des durees par unite et necessitent une quantite
  explicite dans la demande.

Seul un forfait catalogue correspondant exactement peut justifier une valeur
interne. Les historiques actuels guident la decomposition mais leurs totaux ne
sont pas assez ventiles pour justifier un J/H par tache. Toute autre estimation
est donc classee `general_knowledge` dans la structure interne. Le delai ne peut
plus etre choisi par le modele. Le nombre de ressources et la marge de securite
sont saisis a la generation (2 ressources et 10 % par defaut), puis Python
applique la regle metier suivante a chaque tache:

```text
jours de travail = max(1, floor(J/H / ressources))
jours de week-end = floor(jours de travail / 5) x 2
delai calendaire = ceil((jours de travail + jours de week-end) x (1 + marge / 100))
```

Exemple avec une marge choisie de 10 %: 15 J/H avec 2 ressources donne 7 jours
de travail, 2 jours de week-end et un delai final de 10 jours calendaires.

Le montant financier est calcule par Python:

```text
total J/H x 340 DT = montant total HT en DT
```

Le tarif est fixe a 340 DT par jour/Homme dans le code. Le modele n'est pas
autorise a inserer des prix, des taux ou une autre devise dans le texte.

Les forfaits ajoutes au catalogue sont indicatifs et doivent etre valides par
le responsable commercial ou technique avant une utilisation en production.

## Validations

Le pipeline verifie notamment:

- la presence de l'objet, du tableau et de la formule de politesse;
- la conservation des systemes demandes;
- la couverture des exigences;
- la decomposition des objectifs en activites techniques tracables;
- l'association de chaque estimation a une activite validee;
- la coherence minimale entre J/H et delai;
- le format simple ou cahier des charges;
- les calculs financiers;
- l'absence de taux internes, prix libres et devises etrangeres;
- l'absence d'annexes ou conditions de paiement non demandees.

Les avertissements de presentation restent consultatifs. Les exigences
manquantes, affirmations non appuyees et erreurs financieres bloquent
l'acceptation.

Lors d'une revision explicite par un ingenieur, les ecarts semantiques et de
couverture restent visibles mais ne bloquent plus l'enregistrement. La structure,
les calculs et l'absence de taux interne restent proteges. Une reecriture libre
du tableau abandonne volontairement l'ancienne tracabilite automatique.

## Tests

Tests unitaires et d'intégration backend (FastAPI, modèles, workflow complet, RBAC et tickets):

```powershell
python -m pytest -v
```

Tests d'interface frontend (Vite / Vitest / React Testing Library):

```powershell
Set-Location frontend
npm run typecheck
npm run test
```

La suite backend comprend des tests unitaires rapides ainsi que des tests d'intégration complets de bout en bout (`test_integration_workflow.py`) validant le cycle ingénieur -> directeur -> tickets sans nécessiter Ollama. Un test réel de génération par IA nécessite Ollama en cours d'exécution.

## Stockage actuel

Oracle est la source de verite pour le workflow et le corpus RAG. Les CSV
de `data/reference/` restent des references metier versionnees. Les JSON de
`data/processed/` ne servent qu'a initialiser une nouvelle base.

## Deploiement

Pour deploier l'application sur un serveur avec Jenkins et Oracle, consulter
[`SETUP.md`](SETUP.md). Le guide couvre la configuration des variables
d'environnement, la connexion Oracle avec noms de tables a trois lettres,
le telechargement des modeles Ollama, et la configuration d'un reverse proxy
nginx pour la production.
