# Run in an administrator PowerShell window.
New-NetFirewallRule -DisplayName 'Cotrans Web TCP 5003' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 5003
