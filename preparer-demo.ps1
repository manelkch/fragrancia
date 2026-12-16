<#
.SYNOPSIS
  Prépare la plateforme Fragrancia pour la soutenance : démarrage, données, Data Lake, index du Studio
  campagnes, puis vérification de chaque brique. Affiche un bilan OK / A VERIFIER à la fin.

.DESCRIPTION
  A lancer depuis la racine du dépôt (là où se trouve docker-compose.yml), Docker Desktop démarré :

      powershell -ExecutionPolicy Bypass -File .\preparer-demo.ps1

  Options :
    -Fresh          repart de zéro : supprime conteneurs ET volumes (bases, Kafka, lake), puis réinstalle tout.
                    Demande une confirmation.
    -SkipLake       ne vérifie pas / ne lance pas le Data Lake (gain de quelques minutes).
    -Traffic        ouvre une 2e fenêtre qui envoie du trafic réel pendant 15 min (utile avant la démo :
                    l'alerte « pic de commandes » a besoin de 5 min de trafic comme référence).
    -Open           ouvre le front, Grafana, Prometheus et Jaeger dans le navigateur à la fin.

  Le script ne modifie jamais le .env et n'affiche aucun mot de passe.
  Il est relançable autant de fois qu'on veut : ce qui est déjà prêt n'est pas refait.
#>
[CmdletBinding()]
param(
  [switch]$Fresh,
  [switch]$SkipLake,
  [switch]$Traffic,
  [int]$TrafficMinutes = 15,
  [switch]$Open
)

$ErrorActionPreference = 'Continue'   # docker écrit sa progression sur stderr : on teste $LASTEXITCODE
Set-Location -LiteralPath $PSScriptRoot
# 127.0.0.1 et pas localhost : sous Windows, localhost passe d'abord par IPv6 (::1), parfois capté par wslrelay.
$Gateway = 'http://127.0.0.1:8080'
$Results = New-Object System.Collections.Generic.List[object]
$started = Get-Date

# ---------------------------------------------------------------- affichage
function Step($text)  { Write-Host ''; Write-Host "==> $text" -ForegroundColor Cyan }
function Info($text)  { Write-Host "    $text" -ForegroundColor Gray }
function Check($name, [bool]$ok, $detail = '', [switch]$Warn) {
  $state = if ($ok) { 'OK' } elseif ($Warn) { 'A VERIFIER' } else { 'ECHEC' }
  $color = if ($ok) { 'Green' } elseif ($Warn) { 'Yellow' } else { 'Red' }
  Write-Host ("    [{0}] {1} {2}" -f $state, $name, $detail) -ForegroundColor $color
  $Results.Add([pscustomobject]@{ Etat = $state; Verification = $name; Detail = $detail })
}
function Stop-Script($text) { Write-Host ''; Write-Host "ARRET : $text" -ForegroundColor Red; exit 1 }

# ---------------------------------------------------------------- appels HTTP (PowerShell 5.1)
function Invoke-Api {
  param([string]$Method = 'GET', [string]$Path, [string]$Token, $Body, [int]$TimeoutSec = 30, [string]$BaseUrl = $Gateway)
  $headers = @{}
  if ($Token) { $headers['Authorization'] = "Bearer $Token" }
  $p = @{ Uri = "$BaseUrl$Path"; Method = $Method; Headers = $headers; UseBasicParsing = $true; TimeoutSec = $TimeoutSec }
  if ($null -ne $Body) {
    $p['ContentType'] = 'application/json; charset=utf-8'
    $p['Body'] = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Compress -Depth 6))
  }
  $status = 0; $content = $null; $err = $null
  try {
    $r = Invoke-WebRequest @p
    $status = [int]$r.StatusCode; $content = $r.Content
  } catch {
    $err = $_.Exception.Message
    if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode }
  }
  $json = $null
  if ($content) { try { $json = $content | ConvertFrom-Json } catch { } }
  [pscustomobject]@{ Status = $status; Json = $json; Error = $err }
}

$script:LastLoginStatus = $null
function Get-Token([string]$email) {
  # La gateway limite la connexion à 5 essais par minute : on espace les tentatives.
  for ($i = 1; $i -le 12; $i++) {
    $r = Invoke-Api -Method POST -Path '/v1/auth/login' -Body @{ email = $email; password = $env:DEMO_PASSWORD }
    $script:LastLoginStatus = $r.Status
    if ($r.Status -eq 200 -and $r.Json.access_token) { return $r.Json.access_token }
    if ($r.Status -eq 401) { return $null }                       # mauvais mot de passe : inutile d'insister
    if ($r.Status -eq 429) { Info 'limite de connexions atteinte, pause de 60 s'; Start-Sleep 61; continue }
    Info "connexion de $email pas encore possible (code $($r.Status)), nouvel essai dans 15 s"
    Start-Sleep 15
  }
  return $null
}

function Invoke-Sql([string]$sql) {
  # SQL envoyé par l'entrée standard : PowerShell 5.1 abîme les guillemets passés en argument.
  $out = $sql | docker exec -i fragrancia-postgres sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -tA -v ON_ERROR_STOP=1' 2>$null
  if ($LASTEXITCODE -ne 0) { return $null }
  return (($out | Out-String).Trim())
}

function Wait-Until([scriptblock]$test, [int]$seconds, [string]$what, [int]$every = 5) {
  $deadline = (Get-Date).AddSeconds($seconds)
  while ((Get-Date) -lt $deadline) {
    if (& $test) { return $true }
    Start-Sleep $every
  }
  Info "délai dépassé ($seconds s) : $what"
  return $false
}

# ================================================================= 1. Pré-requis
Step '1/9  Pré-requis'
if (-not (Test-Path 'docker-compose.yml')) { Stop-Script 'lancer ce script depuis la racine du dépôt fragrancia.' }
docker info *> $null
if ($LASTEXITCODE -ne 0) { Stop-Script "Docker ne répond pas : démarrer Docker Desktop, attendre qu'il soit prêt, puis relancer." }
Check 'Docker Desktop démarré' $true

if (-not (Test-Path '.env')) { Stop-Script "pas de fichier .env : copier .env.example en .env et le remplir." }
$envVars = @{}
foreach ($line in Get-Content '.env' -Encoding UTF8) {
  if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
    $v = $Matches[2].Trim()
    if ($v.Length -ge 2 -and (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'")))) { $v = $v.Substring(1, $v.Length - 2) }
    $envVars[$Matches[1]] = $v
  }
}
$required = 'POSTGRES_USER','POSTGRES_PASSWORD','POSTGRES_DB','ORDERS_DB_PASSWORD','PAYMENTS_DB_PASSWORD',
  'INVENTORY_DB_PASSWORD','AUTH_DB_PASSWORD','MONGO_INITDB_ROOT_USERNAME','MONGO_INITDB_ROOT_PASSWORD',
  'MINIO_ROOT_USER','MINIO_ROOT_PASSWORD','MINIO_LAKE_READER_PASSWORD','LAKE_DB_PASSWORD','PII_SALT',
  'DEMO_PASSWORD','JWT_SECRET','GRAFANA_ADMIN_PASSWORD','OUTBOX_RELAY_DB_PASSWORD','REALTIME_DB_PASSWORD','DASHBOARD_DB_PASSWORD'
$missing = @($required | Where-Object { -not $envVars[$_] })
if ($missing.Count -gt 0) { Stop-Script ("valeurs vides dans .env : " + ($missing -join ', ')) }
Check '.env complet' $true "($($required.Count) variables obligatoires)"
if ($envVars['DEMO_PASSWORD'] -match '\s') { Check 'DEMO_PASSWORD sans espace' $false 'retirer les espaces du mot de passe de démo' -Warn }
$env:DEMO_PASSWORD = $envVars['DEMO_PASSWORD']
$hasGemini = [bool]$envVars['GEMINI_API_KEY']
Check 'Clé Gemini (Studio campagnes)' $hasGemini $(if ($hasGemini) { '' } else { 'GEMINI_API_KEY vide : le Studio campagnes ne pourra pas rédiger' }) -Warn

# ================================================================= 2. Repartir de zéro (option)
if ($Fresh) {
  Step '2/9  Remise à zéro (option -Fresh)'
  Write-Host '    Cela SUPPRIME toutes les données locales : bases, Kafka, Data Lake, checkpoints, index.' -ForegroundColor Yellow
  $answer = Read-Host '    Taper OUI pour confirmer'
  if ($answer -ne 'OUI') { Stop-Script 'remise à zéro annulée.' }
  docker compose --profile lake --profile tools --profile backup down -v --remove-orphans
  if ($LASTEXITCODE -ne 0) { Stop-Script 'docker compose down a échoué.' }
  Check 'Remise à zéro' $true
} else {
  Step '2/9  Remise à zéro : non demandée (option -Fresh pour repartir de zéro)'
}

# ================================================================= 3. Démarrage
Step '3/9  Démarrage de la plateforme (docker compose up -d --build) : quelques minutes la 1re fois'
docker compose up -d --build
if ($LASTEXITCODE -ne 0) { Stop-Script 'docker compose up a échoué (voir les messages ci-dessus).' }
Check 'Conteneurs lancés' $true

$pgReady = Wait-Until { (docker inspect -f '{{.State.Health.Status}}' fragrancia-postgres 2>$null) -eq 'healthy' } 180 'PostgreSQL'
Check 'PostgreSQL prêt' $pgReady
if (-not $pgReady) { Stop-Script 'PostgreSQL ne démarre pas : docker compose logs postgres' }
$mongoReady = Wait-Until { (docker exec fragrancia-mongo mongosh --quiet --eval 'db.runCommand({ping:1}).ok' 2>$null) -match '1' } 120 'MongoDB'
Check 'MongoDB prêt' $mongoReady

# ================================================================= 4. Données de départ
Step '4/9  Données de départ'
$orders = Invoke-Sql 'SELECT count(*) FROM orders.orders;'
if ($null -eq $orders) { Stop-Script 'impossible de lire orders.orders : docker compose logs postgres' }
if ([int]$orders -gt 0) {
  Info "déjà chargées ($orders commandes) : rien à faire"
} else {
  Info 'base vide : chargement des données (commandes, paiements, stock, comptes de démo, catalogue)'
  docker cp data/seed/postgres_seed.sql fragrancia-postgres:/tmp/postgres_seed.sql | Out-Null
  docker exec fragrancia-postgres sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -v ON_ERROR_STOP=1 -q -f /tmp/postgres_seed.sql' | Out-Null
  if ($LASTEXITCODE -ne 0) { Stop-Script 'chargement de postgres_seed.sql en erreur.' }
  docker cp data/seed/auth_seed.sql fragrancia-postgres:/tmp/auth_seed.sql | Out-Null
  docker exec -e DEMO_PASSWORD fragrancia-postgres sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -v ON_ERROR_STOP=1 -q -v demo_password=$DEMO_PASSWORD -f /tmp/auth_seed.sql' | Out-Null
  if ($LASTEXITCODE -ne 0) { Stop-Script 'chargement de auth_seed.sql en erreur.' }
  docker cp data/seed/catalog.json fragrancia-mongo:/tmp/catalog.json | Out-Null
  docker exec fragrancia-mongo sh -c 'mongoimport --quiet --username $MONGO_INITDB_ROOT_USERNAME --password $MONGO_INITDB_ROOT_PASSWORD --authenticationDatabase admin --db market --collection catalog --jsonArray --mode upsert --upsertFields product_id --file /tmp/catalog.json'
  if ($LASTEXITCODE -ne 0) { Stop-Script 'import du catalogue MongoDB en erreur.' }
  $orders = Invoke-Sql 'SELECT count(*) FROM orders.orders;'
}
Check 'Commandes en base' ([int]$orders -gt 0) "($orders)"
$accounts = Invoke-Sql 'SELECT count(*) FROM auth.users;'
Check 'Comptes de démo' ([int]$accounts -ge 8) "($accounts comptes)"

# ================================================================= 5. Services et gateway
Step '5/9  Services et gateway'
$gql = @{ query = '{ products(limit: 1) { productId name } }' }
$catalogOk = Wait-Until { $r = Invoke-Api -Method POST -Path '/v1/graphql' -Body $gql; $r.Status -eq 200 -and $r.Json.data.products.Count -gt 0 } 240 'catalogue via la gateway' 10
Check 'Gateway + Catalogue (lecture publique)' $catalogOk

$admin = Get-Token 'admin@fragrancia.test'
$why = if ($admin) { '' }
       elseif ($script:LastLoginStatus -eq 401) { 'refusée : le mot de passe de démo de la base ne correspond pas au .env (recharger auth_seed.sql)' }
       elseif ($script:LastLoginStatus -eq 0) { "rien ne répond sur $Gateway : gateway arrêtée, ou port 8080 pris par un autre programme (netstat -ano | findstr :8080)" }
       else { "code $($script:LastLoginStatus) : voir docker compose logs auth gateway" }
Check 'Connexion admin (DEMO_PASSWORD)' ([bool]$admin) $why
if (-not $admin) { Stop-Script 'sans jeton admin, la suite des vérifications est impossible.' }

# Routes du volet 4 / Studio : sous Windows, la gateway relit parfois mal sa configuration au 1er démarrage.
$live = Invoke-Api -Path '/v1/dashboard/live' -Token $admin
if ($live.Status -eq 404) {
  Info 'route /v1/dashboard/live inconnue de la gateway : redémarrage de la gateway'
  docker compose restart gateway | Out-Null
  Start-Sleep 8
  $live = Invoke-Api -Path '/v1/dashboard/live' -Token $admin
}
foreach ($t in @(
    @{ n = 'Commandes  GET /v1/orders';              p = '/v1/orders?limit=1' },
    @{ n = 'Stock      GET /v1/warehouses';          p = '/v1/warehouses' },
    @{ n = 'Commandes  GET /v1/dashboard/summary';   p = '/v1/dashboard/summary' })) {
  $r = Invoke-Api -Path $t.p -Token $admin
  Check $t.n ($r.Status -eq 200) "(code $($r.Status))"
}
Check 'Dashboard  GET /v1/dashboard/live' ($live.Status -eq 200) "(code $($live.Status))"
$noToken = Invoke-Api -Path '/v1/orders?limit=1'
Check 'Sécurité : appel sans jeton refusé (401)' ($noToken.Status -eq 401) "(code $($noToken.Status))"

Start-Sleep 13   # espace les connexions (limite de 5 par minute)
$analyst = Get-Token 'analyst@fragrancia.test'
Check 'Connexion analyst' ([bool]$analyst)
Start-Sleep 13
$client = Get-Token 'lucie.marie@example.com'
Check 'Connexion cliente (boutique)' ([bool]$client)

# ================================================================= 6. Temps réel (volet 4)
Step '6/9  Temps réel : relais outbox, job Spark, Kafka'
if ((docker inspect -f '{{.State.Running}}' fragrancia-kafka 2>$null) -ne 'true') {
  Info 'Kafka arrêté : redémarrage'
  docker compose up -d kafka | Out-Null
  Start-Sleep 20
}
foreach ($c in 'fragrancia-kafka', 'fragrancia-outbox-relay', 'fragrancia-realtime') {
  $running = (docker inspect -f '{{.State.Running}}' $c 2>$null) -eq 'true'
  Check "Conteneur $c" $running
}
$jobUp = Wait-Until {
  $r = Invoke-Api -BaseUrl 'http://127.0.0.1:9090' -Path '/api/v1/query?query=up'
  $r.Status -eq 200 -and @($r.Json.data.result | Where-Object { $_.metric.job -match 'realtime' -and $_.value[1] -eq '1' }).Count -gt 0
} 180 'métriques du job temps réel dans Prometheus' 10
Check 'Job Spark temps réel suivi par Prometheus' $jobUp
$stuck = Invoke-Sql "SELECT (SELECT count(*) FROM orders.outbox WHERE published_at IS NULL) + (SELECT count(*) FROM inventory.outbox WHERE published_at IS NULL);"
Check 'Outbox vide (tout est publié dans Kafka)' ($stuck -eq '0') "($stuck en attente)" -Warn

# ================================================================= 7. Data Lake (volet 2)
if ($SkipLake) {
  Step '7/9  Data Lake : ignoré (option -SkipLake)'
} else {
  Step '7/9  Data Lake : remplissage des entrepôts lu dans le lake'
  $wh = Invoke-Api -Path '/v1/dashboard/warehouses' -Token $admin
  if ($wh.Status -ne 200) {
    Info 'le lake ne répond pas encore : pipeline batch (raw -> staging -> curated -> consumption), 3 à 6 min'
    docker compose --profile lake run --rm lake-batch
    $batchOk = ($LASTEXITCODE -eq 0)
    Check 'Pipeline batch du lake' $batchOk
    docker compose --profile lake up -d lake-stream
    $lakeOk = Wait-Until { (Invoke-Api -Path '/v1/dashboard/warehouses' -Token $admin).Status -eq 200 } 300 'table live du lake' 15
  } else {
    docker compose --profile lake up -d lake-stream | Out-Null   # sans effet s'il tourne déjà
    $lakeOk = $true
  }
  Check 'Dashboard  GET /v1/dashboard/warehouses (lake)' $lakeOk $(if ($lakeOk) { '' } else { 'le front se replie sur le service Stock : la démo reste possible' }) -Warn
}

# ================================================================= 8. Studio campagnes (RAG)
Step '8/9  Studio campagnes : index des fiches'
$idx = Invoke-Api -Path '/v1/assistant/index' -Token $admin
if ($idx.Status -eq 404) {
  docker compose restart gateway | Out-Null; Start-Sleep 8
  $idx = Invoke-Api -Path '/v1/assistant/index' -Token $admin
}
if ($idx.Status -eq 200 -and $idx.Json.ready) {
  Info "index déjà construit ($($idx.Json.products) fiches)"
} else {
  Info "construction de l'index (embeddings calculés en local, 1 à 5 min)"
  $idx = Invoke-Api -Method POST -Path '/v1/assistant/index' -Token $admin -TimeoutSec 900
}
$idxOk = ($idx.Status -eq 200 -and $idx.Json.ready)
Check 'Index du Studio campagnes' $idxOk $(if ($idxOk) { "($($idx.Json.products) fiches)" } else { "(code $($idx.Status)) voir : docker logs fragrancia-assistant --tail 100" })

# ================================================================= 9. Observabilité et état des conteneurs
Step '9/9  Observabilité et état des conteneurs'
foreach ($u in @(
    @{ n = 'Front (application)'; b = 'http://127.0.0.1:8080'; p = '/' },
    @{ n = 'Grafana';             b = 'http://127.0.0.1:3000'; p = '/api/health' },
    @{ n = 'Prometheus';          b = 'http://127.0.0.1:9090'; p = '/-/ready' },
    @{ n = 'Jaeger';              b = 'http://127.0.0.1:16686'; p = '/' },
    @{ n = 'Traefik';             b = 'http://127.0.0.1:8081'; p = '/api/overview' })) {
  $r = Invoke-Api -BaseUrl $u.b -Path $u.p
  Check $u.n ($r.Status -eq 200) "(code $($r.Status))"
}
$down = Invoke-Api -BaseUrl 'http://127.0.0.1:9090' -Path '/api/v1/query?query=up==0'
$downJobs = @($down.Json.data.result | ForEach-Object { $_.metric.job }) | Sort-Object -Unique
Check 'Cibles Prometheus toutes joignables' ($downJobs.Count -eq 0) $(if ($downJobs.Count) { '(injoignables : ' + ($downJobs -join ', ') + ')' } else { '' }) -Warn

$bad = @()
foreach ($l in (docker compose ps -a --format '{{.Name}}|{{.State}}|{{.ExitCode}}' 2>$null)) {
  $f = $l -split '\|'
  if ($f.Count -lt 3) { continue }
  $oneShot = $f[0] -match 'minio-init|minio-access|lake-batch|realtime-check|realtime-simulator|backup'
  if ($f[1] -ne 'running' -and -not ($oneShot -and $f[2] -eq '0')) { $bad += "$($f[0]) ($($f[1]))" }
}
Check 'Aucun conteneur arrêté ou en boucle' ($bad.Count -eq 0) $(if ($bad.Count) { '(' + ($bad -join ', ') + ')' } else { '' })

# ================================================================= Options : trafic et navigateur
if ($Traffic) {
  $sec = $TrafficMinutes * 60
  Start-Process powershell -WorkingDirectory $PSScriptRoot -ArgumentList '-NoExit', '-Command',
    "`$host.UI.RawUI.WindowTitle = 'Fragrancia - trafic de démo'; docker compose run --rm realtime-simulator traffic --duration $sec"
  Info "trafic lancé dans une autre fenêtre pour $TrafficMinutes min"
}
if ($Open) {
  'http://127.0.0.1:8080', 'http://127.0.0.1:3000', 'http://127.0.0.1:9090/alerts', 'http://127.0.0.1:16686' |
    ForEach-Object { Start-Process $_ }
}

# ================================================================= Bilan
$failed = @($Results | Where-Object { $_.Etat -eq 'ECHEC' })
$warned = @($Results | Where-Object { $_.Etat -eq 'A VERIFIER' })
$mins = [math]::Round(((Get-Date) - $started).TotalMinutes, 1)
Write-Host ''
Write-Host '==================================================================' -ForegroundColor Cyan
Write-Host (" Bilan : {0} vérifications, {1} échec(s), {2} à vérifier ({3} min)" -f $Results.Count, $failed.Count, $warned.Count, $mins) -ForegroundColor Cyan
Write-Host '==================================================================' -ForegroundColor Cyan
$Results | Where-Object { $_.Etat -ne 'OK' } | Format-Table -AutoSize | Out-String | Write-Host
if ($failed.Count -eq 0) { Write-Host ' Prêt pour la démo.' -ForegroundColor Green } else { Write-Host ' Corriger les échecs ci-dessus avant la démo.' -ForegroundColor Red }
Write-Host @'

 Adresses
   Application (front + API) : http://127.0.0.1:8080
   Grafana                   : http://127.0.0.1:3000   (tableaux « Microservices » et « Temps réel »)
   Prometheus (alertes)      : http://127.0.0.1:9090/alerts
   Jaeger (traces)           : http://127.0.0.1:16686
   Traefik                   : http://127.0.0.1:8081
   MinIO (lake)              : http://127.0.0.1:9001
 Comptes (mot de passe = DEMO_PASSWORD du .env)
   admin@ / analyst@ / logistics@ / catalog@fragrancia.test, clientes : lucie.marie@example.com

 Scénario volet 4 (2e terminal)
   docker compose run --rm realtime-simulator traffic --duration 600
   docker compose run --rm realtime-simulator rush      # rupture proche
   docker compose run --rm realtime-simulator fraud     # échecs de paiement
   docker compose run --rm realtime-simulator spike     # pic (après 5 min de trafic)
   docker compose run --rm realtime-simulator carts     # paniers abandonnés (visibles après 2 min)
   docker kill fragrancia-realtime ; docker compose up -d realtime   # panne puis reprise
   docker compose run --rm realtime-check               # écart = 0 (trafic terminé)
'@
if ($failed.Count -gt 0) { exit 1 }
