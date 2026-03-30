# Test script for OAuth2 and reminder persistence

Write-Host "Starting PA assistant for OAuth2 test..." -ForegroundColor Green
Write-Host ""

# Start the app and send /calendar command
$pythonPath = "c:\Users\mostr\OneDrive\Documents\GitHub\Perosnal-Assistant\.venv\Scripts\python.exe"
$appPath = "c:\Users\mostr\OneDrive\Documents\GitHub\Perosnal-Assistant\pa\assistant\__main__.py"

# Send /calendar command via stdin
Write-Host "Sending /calendar command to trigger OAuth2 flow..." -ForegroundColor Cyan
Write-Host ""

$process = Start-Process -FilePath $pythonPath -ArgumentList $appPath -NoNewWindow -PassThru -RedirectStandardInput $null -RedirectStandardOutput (New-TemporaryFile) -RedirectStandardError (New-TemporaryFile)

Write-Host "App PID: $($process.Id)" -ForegroundColor Yellow
Write-Host "Waiting for startup (5 seconds)..." -ForegroundColor Dim
Start-Sleep -Seconds 5

Write-Host "Sending: /calendar" -ForegroundColor Cyan
$process.StandardInput.WriteLine("/calendar")
$process.StandardInput.Flush()

Write-Host "Waiting for browser auth prompt (10 seconds)..." -ForegroundColor Dim
Start-Sleep -Seconds 10

Write-Host "" -ForegroundColor Green
Write-Host "If browser opened with Google auth screen, OAuth2 flow is working!" -ForegroundColor Green
Write-Host "" -ForegroundColor Green

$process | Stop-Process -Force -ErrorAction SilentlyContinue
Write-Host "App terminated." -ForegroundColor Yellow
