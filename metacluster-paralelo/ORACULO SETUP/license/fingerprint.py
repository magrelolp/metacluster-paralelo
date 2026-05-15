"""Hardware fingerprinting (Windows-only).

Coleta multiplos identificadores de hardware e gera um hash SHA256 estavel.
Combina 4 componentes — se usuario trocar 1, fingerprint muda mas pode
ser revalidado via portal. Se trocar 3+, considera-se PC novo.

Componentes coletados:
    1. CPU ProcessorId       (wmic)
    2. Motherboard serial    (wmic)
    3. Volume serial C:      (vol)
    4. MAC address primario  (wmic / uuid)
    5. Windows MachineGuid   (registry)

Ordem do hash é deterministica (sorted). Mesmo PC sempre gera o mesmo
fingerprint.
"""
import hashlib
import subprocess
import platform
import uuid


def _run_cmd(cmd, timeout=5):
    """Executa comando e retorna stdout limpo. None em caso de erro."""
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            shell=True, creationflags=0x08000000)  # CREATE_NO_WINDOW
        if result.returncode != 0:
            return None
        return result.stdout.strip()
    except Exception:
        return None


def _get_cpu_id():
    """Processor ID via wmic. Estavel pra mesma CPU."""
    out = _run_cmd('wmic cpu get processorid /format:list')
    if not out:
        return None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith('ProcessorId='):
            val = line.split('=', 1)[1].strip()
            return val if val else None
    return None


def _get_motherboard_serial():
    """Serial da placa-mae via wmic baseboard."""
    out = _run_cmd('wmic baseboard get serialnumber /format:list')
    if not out:
        return None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith('SerialNumber='):
            val = line.split('=', 1)[1].strip()
            if val and val.lower() not in ('to be filled by o.e.m.', 'none', '0'):
                return val
    return None


def _get_disk_serial():
    """Volume serial do disco C: via vol."""
    out = _run_cmd('vol C:')
    if not out:
        return None
    # Output tipico: "Volume Serial Number is XXXX-XXXX"
    for line in out.splitlines():
        if 'Serial' in line or 'serial' in line:
            parts = line.split()
            if parts:
                serial = parts[-1].replace('-', '')
                if len(serial) >= 6:
                    return serial
    return None


def _get_mac_address():
    """MAC address principal via uuid (mais portavel que wmic)."""
    try:
        mac = uuid.getnode()
        # uuid.getnode() pode retornar numero aleatorio se nao achou MAC
        # (bit 47 ligado). Nesse caso, retorna None.
        if (mac >> 40) & 0x1:
            return None
        return ':'.join(('%012X' % mac)[i:i+2] for i in range(0, 12, 2))
    except Exception:
        return None


def _get_machine_guid():
    """Windows MachineGuid do registry (HKLM\\Software\\Microsoft\\Cryptography)."""
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
            0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
        try:
            val, _ = winreg.QueryValueEx(key, "MachineGuid")
            return val
        finally:
            winreg.CloseKey(key)
    except Exception:
        return None


def get_hardware_components():
    """Retorna dict com cada componente coletado (ou None se falhou).

    Util pra debug, telemetry, e pra portal de re-ativacao quando user
    troca peca: comparar componente a componente, decidir se e o mesmo PC.
    """
    return {
        'cpu_id': _get_cpu_id(),
        'mb_serial': _get_motherboard_serial(),
        'disk_serial': _get_disk_serial(),
        'mac': _get_mac_address(),
        'machine_guid': _get_machine_guid(),
        'platform': platform.platform(),
        'node': platform.node(),
    }


def get_hardware_fingerprint():
    """Hash SHA256 dos 4 componentes principais ordenados.

    So usa os 4 componentes "fortes" (cpu_id, mb_serial, disk_serial,
    machine_guid) — MAC fica fora do hash principal porque pode mudar
    com adapter virtual (VPN, VirtualBox, etc).

    Componentes None sao representados como string 'NONE' — fingerprint
    ainda e estavel mesmo se 1 ou 2 componentes nao retornarem.
    """
    comps = get_hardware_components()
    parts = [
        f"cpu={comps['cpu_id'] or 'NONE'}",
        f"mb={comps['mb_serial'] or 'NONE'}",
        f"disk={comps['disk_serial'] or 'NONE'}",
        f"guid={comps['machine_guid'] or 'NONE'}",
    ]
    raw = '|'.join(sorted(parts))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


if __name__ == '__main__':
    # Debug: roda standalone pra ver o que coleta
    print("Hardware components:")
    for k, v in get_hardware_components().items():
        print(f"  {k}: {v}")
    print(f"\nFingerprint (SHA256): {get_hardware_fingerprint()}")
