# Installs the Microsoft Store package on a build machine beside a copy from the installer, the way someone who
# switches to the Store has it, and checks that:
#   - it won't copy leagues while the other copy is open, and copies them once it's closed
#   - the engine runs from the read-only app folder, and its data stays in the Store app's own folder
#   - it leaves updates to the Store
#   - uninstalling removes its data, and never touches the other copy's
#
# Only for throwaway machines: it trusts a certificate made on the spot, because Windows installs signed packages
# only (the Store signs the real one).
param(
  [Parameter(Mandatory)] [string] $Package,   # the .appx
  [Parameter(Mandatory)] [string] $Installed  # the folder the installer put Courtside in
)
$ErrorActionPreference = "Stop"
if (-not $env:CI) { throw "This trusts a test certificate and installs an app: run it on a build machine only." }

function Assert($ok, $what) {
  if (-not $ok) { throw "Failed: $what" }
  "ok: $what"
}
# What's running, what the Store copy has written, and what Windows says about it, for when something never happens.
function Show-State {
  $running = @(Get-Process Courtside, courtside-engine -ErrorAction Ignore)
  "$($running.Count) Courtside processes running"
  $running | ForEach-Object { "  $($_.Id) $($_.StartTime.ToString('HH:mm:ss')) '$($_.MainWindowTitle)' $($_.Path)" }
  Get-ChildItem "$env:LOCALAPPDATA\Packages\Courtside*\LocalState" -Recurse -Depth 2 -ErrorAction Ignore |
    ForEach-Object { "  $($_.LastWriteTime.ToString('HH:mm:ss')) $($_.Length) $($_.FullName)" }
  Get-Content "$env:LOCALAPPDATA\Packages\Courtside*\LocalState\Courtside\logs\engine.log" -Tail 20 -ErrorAction Ignore
  foreach ($log in "Application", "Microsoft-Windows-AppModel-Runtime/Admin", "Microsoft-Windows-TWinUI/Operational") {
    Get-WinEvent -FilterHashtable @{ LogName = $log; StartTime = (Get-Date).AddMinutes(-4) } -ErrorAction Ignore |
      Select-Object -First 15 | ForEach-Object { "  [$log] $($_.TimeCreated.ToString('HH:mm:ss')) $($_.Id) $($_.Message -replace '\s+', ' ')" }
  }
}
function Wait-For($what, [scriptblock] $check, $seconds = 120) {
  for ($i = 0; $i -lt $seconds; $i++) {
    $found = & $check
    if ($found) { return $found }
    Start-Sleep 1
  }
  Show-State | Out-Host
  throw "Timed out waiting for $what"
}
# The address of the engine running from under `$folder`, once it answers.
function Get-Engine($folder) {
  $engines = Get-Process courtside-engine -ErrorAction Ignore | Where-Object { $_.Path -like "$folder\*" }
  foreach ($c in Get-NetTCPConnection -State Listen -ErrorAction Ignore | Where-Object { $_.OwningProcess -in $engines.Id }) {
    $url = "http://127.0.0.1:$($c.LocalPort)"
    try { if ((Invoke-WebRequest "$url/api/health" -TimeoutSec 5).StatusCode -eq 200) { return $url } } catch { }
  }
}
# Closes Courtside as its X button does, and waits until the engine is gone too.
function Close-Courtside($folder) {
  Wait-For "Courtside to close" {
    $running = @(Get-Process Courtside, courtside-engine -ErrorAction Ignore | Where-Object { $_.Path -like "$folder\*" })
    $running | Where-Object { $_.MainWindowHandle -ne 0 } | ForEach-Object { $_.CloseMainWindow() | Out-Null }
    $running.Count -eq 0
  } 60 | Out-Null
}
# Every file in a folder with its hash, to tell whether anything changed.
function Get-Contents($folder) {
  (Get-ChildItem $folder -Recurse -File | Sort-Object FullName | ForEach-Object { "$($_.FullName) $((Get-FileHash $_.FullName).Hash)" }) -join "`n"
}
function Invoke-Sql($db, $sql) {
  $out = python -c "import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); print(c.execute(sys.argv[2]).fetchall()); c.commit(); c.close()" $db $sql
  if ($LASTEXITCODE -ne 0) { throw "SQL failed on ${db}: $sql" }
  $out
}

# What a window says, title and all.
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
function Get-WindowText($process) {
  $window = [Windows.Automation.AutomationElement]::FromHandle($process.MainWindowHandle)
  $parts = $window.FindAll([Windows.Automation.TreeScope]::Descendants, [Windows.Automation.Condition]::TrueCondition)
  (@($window) + @($parts) | ForEach-Object { $_.Current.Name }) -join " | "
}

# Sign a copy, so the package that goes to the Store stays as it was built.
$signed = "$env:RUNNER_TEMP\store-test.appx"
Copy-Item $Package $signed
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead($signed)
$reader = [IO.StreamReader]::new($zip.GetEntry("AppxManifest.xml").Open())
$identity = ([xml]$reader.ReadToEnd()).Package.Identity
$reader.Dispose(); $zip.Dispose()
$cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject $identity.Publisher -CertStoreLocation Cert:\CurrentUser\My
Export-Certificate -Cert $cert -FilePath "$env:RUNNER_TEMP\store-test.cer" | Out-Null
Import-Certificate -FilePath "$env:RUNNER_TEMP\store-test.cer" -CertStoreLocation Cert:\LocalMachine\TrustedPeople | Out-Null
$signtool = Get-Item "${env:ProgramFiles(x86)}\Windows Kits\10\bin\10.*\x64\signtool.exe" |
  Sort-Object { [version]$_.Directory.Parent.Name } | Select-Object -Last 1
& $signtool sign /fd SHA256 /sha1 $cert.Thumbprint $signed
if ($LASTEXITCODE -ne 0) { throw "Couldn't sign the test copy" }

"--- A downloaded copy, with something in its database"
$old = "$env:APPDATA\Courtside"
Start-Process "$Installed\Courtside.exe"
Wait-For "the downloaded copy's engine" { Get-Engine $Installed }

"--- The Store copy, opened while the downloaded one is still open"
Add-AppxPackage $signed
$app = Get-AppxPackage $identity.Name
Assert ($app.Status -eq "Ok") "Windows installed $($app.PackageFullName)"
$data = "$env:LOCALAPPDATA\Packages\$($app.PackageFamilyName)"
$own = "$data\LocalState\Courtside"
$open = { Start-Process "shell:AppsFolder\$($app.PackageFamilyName)!Courtside" }
& $open
$asks = Wait-For "the Store copy to show something" {
  Get-Process Courtside -ErrorAction Ignore | Where-Object { $_.Path -like "$($app.InstallLocation)\*" -and $_.MainWindowHandle -ne 0 }
}
Start-Sleep 1
$says = Get-WindowText $asks
"   it says: $says"
Assert ($says -match "Close the other Courtside first") "it asks for the other copy to be closed"
$copied = @(Get-ChildItem $own -Recurse -ErrorAction Ignore | Where-Object { $_.Name -match "^(importing|engine-secret|engine-cache|courtside\.db.*)$" })
Assert ($copied.Count -eq 0) "it copied nothing while the other copy was open"
$asks.CloseMainWindow() | Out-Null
Wait-For "the Store copy to quit" { -not (Get-Process Courtside -ErrorAction Ignore | Where-Object { $_.Path -like "$($app.InstallLocation)\*" }) } | Out-Null

"--- The Store copy, once the downloaded one is closed"
Close-Courtside $Installed
Invoke-Sql "$old\courtside.db" "CREATE TABLE store_test AS SELECT 'from the downloaded copy' AS note" | Out-Null
$secret = Get-Content "$old\engine-secret" -Raw
$before = Get-Contents $old
& $open; & $open # a double-click: only one may copy the leagues
Wait-For "the Store copy's engine" { Get-Engine $app.InstallLocation }
Assert (Test-Path "$own\courtside.db") "its database is in its own folder"
Assert ((Invoke-Sql "$own\courtside.db" "SELECT note FROM store_test") -match "from the downloaded copy") "the leagues came across"
$engines = @(Get-Process courtside-engine | Where-Object { $_.Path -like "$($app.InstallLocation)\*" })
Assert ($engines.Count -eq 1) "a double-click opened it once"
Assert ((Get-Content "$own\engine-secret" -Raw) -eq $secret) "so did the key to their saved sign-ins"
Assert (Test-Path "$own\logs\engine.log") "its logs are where Help > Open engine log looks"
Start-Sleep 25 # a downloaded copy would have looked for an update by now
Assert (-not (Test-Path "$own\logs\updates.log")) "it leaves updates to the Store"
Assert ((Get-Contents $old) -eq $before) "every file of the downloaded copy is unchanged"
Assert (-not (Test-Path "$own\importing")) "nothing half-copied is left behind"
$redirected = @(Get-ChildItem "$data\LocalCache" -Recurse -File -ErrorAction Ignore)
$redirected | ForEach-Object { "   redirected by Windows: $($_.FullName.Substring($data.Length))" }
Assert (-not ($redirected | Where-Object { $_.Name -match "courtside\.db|engine-secret" })) "no second copy of its data in Windows' hidden folder"
Close-Courtside $app.InstallLocation

"--- Opened again: it keeps its own data rather than copying again"
Invoke-Sql "$own\courtside.db" "UPDATE store_test SET note = 'changed in the Store copy'" | Out-Null
& $open
Wait-For "the Store copy's engine" { Get-Engine $app.InstallLocation }
Assert ((Invoke-Sql "$own\courtside.db" "SELECT note FROM store_test") -match "changed in the Store copy") "it kept its own leagues"
Close-Courtside $app.InstallLocation

"--- Uninstalled"
Remove-AppxPackage $app.PackageFullName
Wait-For "Windows to delete the Store copy's data" { -not (Test-Path $own) } 60 | Out-Null
Assert ((Get-Contents $old) -eq $before) "the downloaded copy's files are all still there, unchanged"
