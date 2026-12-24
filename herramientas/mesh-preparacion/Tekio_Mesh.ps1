# ==============================================================================
# TEKIO ELECTRONICS - MESH DE PREPARACION DE LAPTOPS (v2.0)
# Extrae hardware real + mapea SKUs oficiales de Tekio + maneja Serial BIOS != Sistema
# Genera CSV UTF-8 con BOM 100% compatible con Carga Masiva de Preparaciones Tekio
# ==============================================================================

$ErrorActionPreference = "SilentlyContinue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$FechaHoy = (Get-Date).ToString("yyyy-MM-dd")
$ArchivoCsv = Join-Path $ScriptDir "Preparaciones_Tekio_$FechaHoy.csv"
$ArchivoConfig = Join-Path $ScriptDir "tekio_mesh_tecnico.txt"

Clear-Host
Write-Host "======================================================================" -ForegroundColor DarkYellow
Write-Host "         TEKIO ELECTRONICS - MESH DE PREPARACION DE LAPTOPS v2        " -ForegroundColor Yellow
Write-Host "======================================================================" -ForegroundColor DarkYellow
Write-Host "Leyendo hardware de la placa, por favor espera unos segundos..." -ForegroundColor Cyan

# --- 1. Datos de sistema y BIOS ---
$cs = Get-CimInstance Win32_ComputerSystem
$csp = Get-CimInstance Win32_ComputerSystemProduct
$bios = Get-CimInstance Win32_BIOS
$os = Get-CimInstance Win32_OperatingSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$gpus = Get-CimInstance Win32_VideoController

$Marca = ($cs.Manufacturer).Trim()
$ModeloRaw = ($cs.Model).Trim()
$VersionProd = ($csp.Version).Trim()
if ($Marca -match "LENOVO" -and $VersionProd -and $VersionProd -notmatch "None|Not Specified|To be filled") {
    $Modelo = "$VersionProd ($ModeloRaw)"
} else {
    $Modelo = $ModeloRaw
}

$SerialBios = ($bios.SerialNumber).Trim()
$WindowsOS = "$($os.Caption) ($($os.Version))".Trim()

# Licencia BIOS (OEM)
$LicBios = ""
try {
    $sls = Get-CimInstance -Query "SELECT OA3xOriginalProductKey FROM SoftwareLicensingService"
    if ($sls -and $sls.OA3xOriginalProductKey) {
        $LicBios = $sls.OA3xOriginalProductKey.Trim()
    } else {
        $LicBios = "Sin clave OEM en BIOS"
    }
} catch {
    $LicBios = "No disponible"
}

$Procesador = ($cpu.Name).Trim()
$GpuLista = @()
foreach ($g in $gpus) {
    if ($g.Name -and $g.Name.Trim() -ne "") { $GpuLista += $g.Name.Trim() }
}
$GpuVideo = ($GpuLista -join " | ")

# --- 2. RAM Detectada en Placa ---
$ramMods = Get-CimInstance Win32_PhysicalMemory
$ramPartes = @()
$ramTotalGB = 0
$ramTipoDetectado = "DDR4"
$ramCount = 0

foreach ($m in $ramMods) {
    $gb = [math]::Round($m.Capacity / 1GB)
    if ($gb -gt 0) {
        $ramCount++
        $ramTotalGB += $gb
        $spd = if ($m.Speed) { "$($m.Speed)MHz" } else { "" }
        # SMBIOSMemoryType: 24=DDR3, 26=DDR4, 34=DDR5
        if ($m.SMBIOSMemoryType -eq 24 -or ($m.Speed -and $m.Speed -le 1866)) {
            $ramTipoDetectado = "DDR3"
        } elseif ($m.SMBIOSMemoryType -eq 26 -or $m.SMBIOSMemoryType -eq 34 -or ($m.Speed -and $m.Speed -ge 2133)) {
            $ramTipoDetectado = "DDR4"
        }
        $ramPartes += if ($spd) { "${gb}GB ($spd)" } else { "${gb}GB" }
    }
}
$RamDetectada = if ($ramCount -gt 0) {
    "${ramCount}x Módulo(s): $($ramPartes -join ' + ') ($ramTotalGB GB Total)"
} else {
    "No detectada"
}

# Sugerencia automática de SKU RAM oficial Tekio
$SkuRamSugerido = ""
$CantRamSugerida = $ramCount
if ($ramTipoDetectado -eq "DDR3") {
    if ($ramTotalGB -eq 4 -or ($ramCount -eq 2 -and $ramTotalGB -eq 8)) {
        $SkuRamSugerido = "RAM-DDR3-4GB"
    } else {
        $SkuRamSugerido = "RAM-DDR3-8GB"
    }
} else {
    $SkuRamSugerido = "COMP-0057"  # memoria ram ddr4 8gb en catálogo Tekio
}

# --- 3. Discos Detectados en Placa (filtrando USB / Pendrives / JMicron) ---
$discos = Get-CimInstance Win32_DiskDrive
$discosInternos = @()
$skuDiscoSugerido = ""

foreach ($d in $discos) {
    $iface = "$($d.InterfaceType)"
    $media = "$($d.MediaType)"
    $dModel = "$($d.Model)".Trim()
    # Ignorar pendrives y cajas USB externas
    if ($iface -match "USB" -or $media -match "External|Removable" -or $dModel -match "USB|JMicron|Flash|Cruzer|DataTraveler|Mass Storage") {
        continue
    }
    $gbReal = [math]::Round($d.Size / 1GB)
    if ($gbReal -le 0) { continue }
    $discosInternos += "$dModel (${gbReal}GB)"

    # Inferir SKU estándar oficial de Tekio
    $esM2 = ($dModel -match "NVMe|M\.2|2280|SC311|SC401|SN520|PM9|KBG|MZ-?NLN|MTFDDAK|SD9SN|LITEON CV")
    if ($esM2) {
        if ($gbReal -le 150) { $skuDiscoSugerido = "SSD-M2-128GB" }
        elseif ($gbReal -le 300) { $skuDiscoSugerido = "SSD-NVME-2280-256" }
        else { $skuDiscoSugerido = "SSD-M2-512GB" }
    } else {
        if ($gbReal -le 150) { $skuDiscoSugerido = "COMP-0053" }
        else { $skuDiscoSugerido = "COMP-0054" }
    }
}
$DiscoDetectado = if ($discosInternos.Count -gt 0) { $discosInternos -join " | " } else { "No detectado" }

# --- 4. Salud Real de Batería ---
$BateriaSalud = "Sin batería / No detectada"
try {
    $batStatic = Get-CimInstance -Namespace root\wmi -ClassName BatteryStaticData | Select-Object -First 1
    $batFull = Get-CimInstance -Namespace root\wmi -ClassName BatteryFullChargedCapacity | Select-Object -First 1
    if ($batStatic -and $batFull -and $batStatic.DesignedCapacity -gt 0) {
        $pct = [math]::Round(($batFull.FullChargedCapacity / $batStatic.DesignedCapacity) * 100, 1)
        if ($pct -gt 100) { $pct = 100.0 }
        $BateriaSalud = "$pct% ($($batFull.FullChargedCapacity) / $($batStatic.DesignedCapacity) mWh)"
    } else {
        $batWin = Get-CimInstance Win32_Battery | Select-Object -First 1
        if ($batWin) {
            $BateriaSalud = "Presente (Carga actual: $($batWin.EstimatedChargeRemaining)%)"
        }
    }
} catch {}

# --- 5. MAC Address ---
$MacAddr = ""
try {
    $nic = Get-CimInstance Win32_NetworkAdapterConfiguration | Where-Object { $_.MACAddress -and $_.IPEnabled } | Select-Object -First 1
    if (-not $nic) {
        $nic = Get-CimInstance Win32_NetworkAdapterConfiguration | Where-Object { $_.MACAddress } | Select-Object -First 1
    }
    if ($nic) { $MacAddr = $nic.MACAddress.Trim() }
} catch {}

# --- MOSTRAR RESUMEN DETECTADO ---
Write-Host ""
Write-Host "================ HARDWARE DETECTADO EN ESTA LAPTOP ================" -ForegroundColor Green
Write-Host "  Marca / Modelo : $Marca | $Modelo"
Write-Host "  Serial BIOS    : $SerialBios" -ForegroundColor Yellow
Write-Host "  Procesador     : $Procesador"
Write-Host "  GPU / Video    : $GpuVideo"
Write-Host "  RAM Placa      : $RamDetectada  [Tipo: $ramTipoDetectado]"
Write-Host "  Disco Interno  : $DiscoDetectado"
Write-Host "  Batería Salud  : $BateriaSalud"
Write-Host "  Windows        : $WindowsOS"
Write-Host "  MAC Address    : $MacAddr"
Write-Host "===================================================================" -ForegroundColor Green
Write-Host ""

# --- 6. Datos interactivos rápidos del técnico ---
$TecnicoDefault = if (Test-Path $ArchivoConfig) { (Get-Content $ArchivoConfig -Raw).Trim() } else { "CRISTIHAN SOTO" }
$TecnicoIn = Read-Host "Tecnico [ENTER = $TecnicoDefault]"
$Tecnico = if ([string]::IsNullOrWhiteSpace($TecnicoIn)) { $TecnicoDefault } else { $TecnicoIn.Trim() }
Set-Content -Path $ArchivoConfig -Value $Tecnico -Encoding UTF8

# OPCION SERIAL DISTINTO AL DE LA BIOS
Write-Host ""
Write-Host "Serial detectado en BIOS: $SerialBios" -ForegroundColor Yellow
$SerialSistemaIn = Read-Host "¿Es el mismo serial registrado en Tekio? (ENTER = Si | o escribe/escanea el serial del sistema)"
$ObsPartes = @()
if ([string]::IsNullOrWhiteSpace($SerialSistemaIn) -or $SerialSistemaIn.Trim().ToUpper() -eq $SerialBios.ToUpper()) {
    $SerialFinal = $SerialBios
} else {
    $SerialFinal = $SerialSistemaIn.Trim().ToUpper()
    $ObsPartes += "[Serial BIOS distinto: $SerialBios]"
    Write-Host "  -> Se usara '$SerialFinal' en el Excel y se guardo BIOS '$SerialBios' en observaciones." -ForegroundColor Cyan
}

# --- 7. Selección de RAM Agregada (SKUs oficiales de Tekio) ---
Write-Host ""
Write-Host "--- RAM AGREGADA DESDE ALMACEN (sugerido: $SkuRamSugerido) ---" -ForegroundColor Cyan
Write-Host "  0 = Ninguna (ya venia en la laptop)"
Write-Host "  1 = RAM-DDR3-4GB        (RAM DDR3 4GB)"
Write-Host "  2 = RAM-DDR3-8GB        (RAM DDR3 8GB)"
Write-Host "  3 = RAM-DDR3-NUEVA-8GB  (RAM DDR3 Nueva 8GB)"
Write-Host "  4 = COMP-0057           (Memoria RAM DDR4 8GB)"
Write-Host "  5 = Escribir otro SKU manualmente"
$opRam = Read-Host "Elige opcion RAM [ENTER = 0 Ninguna]"
$RamAgregada = ""
$RamAlmacen = ""
$RamCantidad = ""
switch ($opRam.Trim()) {
    "1" { $RamAgregada = "RAM-DDR3-4GB" }
    "2" { $RamAgregada = "RAM-DDR3-8GB" }
    "3" { $RamAgregada = "RAM-DDR3-NUEVA-8GB" }
    "4" { $RamAgregada = "COMP-0057" }
    "5" { $RamAgregada = (Read-Host "Escribe el SKU exacto de RAM").Trim().ToUpper() }
    default { $RamAgregada = "" }
}
if ($RamAgregada) {
    $rcIn = Read-Host "Cantidad de modulos de $RamAgregada agregados [ENTER = 1]"
    $RamCantidad = if ([string]::IsNullOrWhiteSpace($rcIn)) { "1" } else { $rcIn.Trim() }
    $raIn = Read-Host "Almacen origen RAM [ENTER = Depósito]"
    $RamAlmacen = if ([string]::IsNullOrWhiteSpace($raIn)) { "Depósito" } else { $raIn.Trim() }
}

# --- 8. Selección de Disco Agregado (SKUs oficiales de Tekio) ---
Write-Host ""
Write-Host "--- DISCO AGREGADO DESDE ALMACEN (sugerido: $skuDiscoSugerido) ---" -ForegroundColor Cyan
Write-Host "  0 = Ninguno (ya venia en la laptop)"
Write-Host "  1 = COMP-0053           (DISCO SSD 2.5 SATA 120GB)"
Write-Host "  2 = COMP-0054           (DISCO SSD 2.5 SATA 256GB)"
Write-Host "  3 = SSD-M2-128GB        (Disco SSD M.2 128GB)"
Write-Host "  4 = SSD-NVME-2280-256   (Disco NVMe M.2 2280 256GB)"
Write-Host "  5 = SSD-M2-512GB        (Disco SSD M.2 512GB)"
Write-Host "  6 = Escribir otro SKU manualmente"
$opDisco = Read-Host "Elige opcion Disco [ENTER = 0 Ninguno]"
$DiscoAgregado = ""
$DiscoAlmacen = ""
$DiscoCantidad = ""
switch ($opDisco.Trim()) {
    "1" { $DiscoAgregado = "COMP-0053" }
    "2" { $DiscoAgregado = "COMP-0054" }
    "3" { $DiscoAgregado = "SSD-M2-128GB" }
    "4" { $DiscoAgregado = "SSD-NVME-2280-256" }
    "5" { $DiscoAgregado = "SSD-M2-512GB" }
    "6" { $DiscoAgregado = (Read-Host "Escribe el SKU exacto de Disco").Trim().ToUpper() }
    default { $DiscoAgregado = "" }
}
if ($DiscoAgregado) {
    $dcIn = Read-Host "Cantidad de discos $DiscoAgregado agregados [ENTER = 1]"
    $DiscoCantidad = if ([string]::IsNullOrWhiteSpace($dcIn)) { "1" } else { $dcIn.Trim() }
    $daIn = Read-Host "Almacen origen Disco [ENTER = Depósito]"
    $DiscoAlmacen = if ([string]::IsNullOrWhiteSpace($daIn)) { "Depósito" } else { $daIn.Trim() }
}

# --- 9. Otros componentes opcionales (Batería / Pantalla / Teclado / Otros) ---
Write-Host ""
$BatAgregada = (Read-Host "Bateria agregada (SKU ej. BAT-3HWPP, COMP-0061, BAT-BIOS) [ENTER = Ninguna]").Trim().ToUpper()
$BatAlmacen = ""; $BatCantidad = ""
if ($BatAgregada) { $BatAlmacen = "Depósito"; $BatCantidad = "1" }

$PantAgregada = (Read-Host "Pantalla agregada (SKU) [ENTER = Ninguna]").Trim().ToUpper()
$PantAlmacen = ""; $PantCantidad = ""
if ($PantAgregada) { $PantAlmacen = "Depósito"; $PantCantidad = "1" }

$TecAgregado = (Read-Host "Teclado agregado (SKU) [ENTER = Ninguno]").Trim().ToUpper()
$TecAlmacen = ""; $TecCantidad = ""
if ($TecAgregado) { $TecAlmacen = "Depósito"; $TecCantidad = "1" }

$OtrosAgregado = (Read-Host "Otro componente/cargador agregado (SKU) [ENTER = Ninguno]").Trim().ToUpper()
$OtrosAlmacen = ""; $OtrosCantidad = ""
if ($OtrosAgregado) { $OtrosAlmacen = "Depósito"; $OtrosCantidad = "1" }

# --- 10. Reparación especial / Incidencia / Observaciones ---
$RepEspecial = (Read-Host "Reparacion especial (ej. cambio puerto de carga) [ENTER = Ninguna]").Trim()
$PagoRepEspecial = ""
if ($RepEspecial) {
    $PagoRepEspecial = (Read-Host "Pago reparacion especial USD (ej. 5) [ENTER = 0]").Trim()
}

$RepFaltante = (Read-Host "Repuesto faltante / Incidencia [ENTER = Ninguno -> LISTO]").Trim()
$Prioridad = ""
if ($RepFaltante) {
    $pIn = (Read-Host "Prioridad (ALTA / MEDIA / BAJA) [ENTER = MEDIA]").Trim().ToUpper()
    $Prioridad = if ($pIn) { $pIn } else { "MEDIA" }
}

$ObsManual = (Read-Host "Observaciones adicionales [ENTER = Ninguna]").Trim()
if ($ObsManual) { $ObsPartes += $ObsManual }
$ObsFinal = ($ObsPartes -join " | ")

# --- 11. Exportar fila al CSV oficial de Tekio (36 columnas exactas) ---
$Fila = [PSCustomObject]@{
    Fecha                        = $FechaHoy
    Tecnico                      = $Tecnico
    Marca                        = $Marca
    Modelo                       = $Modelo
    Serial                       = $SerialFinal
    Windows                      = $WindowsOS
    Licencia_BIOS                = $LicBios
    Procesador                   = $Procesador
    GPU_Video                    = $GpuVideo
    RAM_Detectada_Placa          = $RamDetectada
    Disco_Detectado_Placa        = $DiscoDetectado
    Bateria_Salud_Real           = $BateriaSalud
    MAC_Address                  = $MacAddr
    RAM_Agregada                 = $RamAgregada
    RAM_Almacen                  = $RamAlmacen
    Disco_Agregado               = $DiscoAgregado
    Disco_Almacen                = $DiscoAlmacen
    Bateria_Agregada             = $BatAgregada
    Bateria_Almacen              = $BatAlmacen
    Pantalla_Agregada            = $PantAgregada
    Pantalla_Almacen             = $PantAlmacen
    Teclado_Agregado             = $TecAgregado
    Teclado_Almacen              = $TecAlmacen
    Otros_Agregado               = $OtrosAgregado
    Otros_Almacen                = $OtrosAlmacen
    Repuesto_Faltante            = $RepFaltante
    Prioridad                    = $Prioridad
    Observaciones_Tecnico        = $ObsFinal
    RAM_Cantidad                 = $RamCantidad
    Disco_Cantidad               = $DiscoCantidad
    Bateria_Cantidad             = $BatCantidad
    Pantalla_Cantidad            = $PantCantidad
    Teclado_Cantidad             = $TecCantidad
    Otros_Cantidad               = $OtrosCantidad
    Reparacion_Especial          = $RepEspecial
    Pago_Reparacion_Especial_USD = $PagoRepEspecial
}

# Escribir CSV con UTF-8 BOM (cero mojibake en Excel y Tekio)
$csvLines = $Fila | ConvertTo-Csv -NoTypeInformation
if (-not (Test-Path $ArchivoCsv)) {
    $utf8Bom = New-Object System.Text.UTF8Encoding $true
    [System.IO.File]::WriteAllLines($ArchivoCsv, $csvLines, $utf8Bom)
} else {
    $utf8NoBom = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::AppendAllLines($ArchivoCsv, @($csvLines[1]), $utf8NoBom)
}

Write-Host ""
Write-Host "======================================================================" -ForegroundColor Green
Write-Host "  LISTO! Equipo '$SerialFinal' guardado en:" -ForegroundColor Green
Write-Host "  $ArchivoCsv" -ForegroundColor White
Write-Host "  Sube este archivo directo en Tekio -> Taller -> Carga Masiva." -ForegroundColor Yellow
Write-Host "======================================================================" -ForegroundColor Green
