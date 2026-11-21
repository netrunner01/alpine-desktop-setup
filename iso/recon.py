"""Read-only Alpine environment inventory. Detection is never functional proof."""
import json,subprocess
from pathlib import Path

def read(path):
    try:return Path(path).read_text().strip()
    except OSError:return None

def main():
    result=dict(alpine_release=read('/etc/alpine-release'),boot_mode='UEFI' if Path('/sys/firmware/efi').exists() else 'BIOS',meminfo=read('/proc/meminfo'),functionality='UNVERIFIED',target_configuration='UNVERIFIED: no target filesystem is mounted or inspected automatically',observations={})
    commands={'architecture':['/sbin/apk','--print-arch'],'interfaces':['/sbin/ip','-details','link'],'addresses':['/sbin/ip','address'],'routes':['/sbin/ip','route'],'storage':['/bin/lsblk','-o','NAME,TYPE,SIZE,FSTYPE,MOUNTPOINTS,MODEL,SERIAL'],'pci':['/usr/sbin/lspci','-nnk'],'usb':['/usr/sbin/lsusb'],'loaded_modules':['/sbin/lsmod'],'firmware_packages':['/sbin/apk','info','-e','linux-firmware']}
    for name,command in commands.items():
        try:
            p=subprocess.run(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=10)
            result['observations'][name]=dict(exit_status=p.returncode,output=p.stdout,status='PASS' if p.returncode==0 else 'UNVERIFIED',scope='inventory only')
        except (OSError,subprocess.TimeoutExpired) as exc:result['observations'][name]=dict(status='UNVERIFIED',reason=str(exc))
    result['network_connectivity']='UNVERIFIED: addresses/routes are not a connectivity test; no probe traffic sent'
    result['hardware_functionality']='UNVERIFIED: PCI/USB identity and bound drivers do not establish graphics/audio/Wi-Fi operation'
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
