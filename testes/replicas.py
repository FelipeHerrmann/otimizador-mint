#!/usr/bin/env python3
"""Réplicas do /sys e do /proc de outros PCs, para testar a detecção de hardware sem ter o PC.

Uso:  python3 testes/replicas.py            -> monta as réplicas em /tmp e roda a detecção em cada uma
      python3 testes/replicas.py --montar   -> só monta (imprime as pastas)

Cada réplica imita o que o kernel mostra num tipo de PC que o autor não tem: notebook ThinkPad com Intel,
notebook barato com eMMC e PC de mesa antigo com HD, SSD SATA, pendrive, placa AMD e NVIDIA com nouveau.
A detecção lê essas pastas pela variável CCFH_RAIZ (saude_discos.py e saude_componentes.py).
"""
import os
import shutil
import subprocess
import sys
import tempfile

AQUI = os.path.dirname(os.path.realpath(__file__))
APP = os.path.join(os.path.dirname(AQUI), "otimizador-mint")


class Replica:
    def __init__(self, raiz):
        self.raiz = raiz

    def arq(self, caminho, conteudo=""):
        p = self.raiz + caminho
        os.makedirs(os.path.dirname(p), exist_ok=True)
        modo = "wb" if isinstance(conteudo, bytes) else "w"
        with open(p, modo) as f:
            if not isinstance(conteudo, bytes):
                conteudo = str(conteudo) + ("" if str(conteudo).endswith("\n") else "\n")
            f.write(conteudo)

    def pasta(self, caminho):
        os.makedirs(self.raiz + caminho, exist_ok=True)

    def link(self, caminho, alvo):
        p = self.raiz + caminho
        os.makedirs(os.path.dirname(p), exist_ok=True)
        os.makedirs(self.raiz + alvo, exist_ok=True)
        os.symlink(self.raiz + alvo, p)

    def arqs(self, base, **valores):
        for k, v in valores.items():
            self.arq(f"{base}/{k}", v)

    # ---- peças comuns
    def dmi(self, **v):
        self.arqs("/sys/class/dmi/id", **v)

    def cpu(self, modelo, fab, nucleos, threads, max_khz, driver, gov, epp="", microcode="0x1"):
        linhas = []
        for i in range(threads):
            base = f"/sys/devices/system/cpu/cpu{i}"
            self.arqs(base + "/topology", physical_package_id=0, die_id=0, core_id=i % nucleos)
            self.arqs(base + "/cpufreq", scaling_cur_freq=int(max_khz * 0.45) + i * 1000, cpuinfo_max_freq=max_khz,
                      scaling_driver=driver, scaling_governor=gov,
                      **({"energy_performance_preference": epp} if epp else {}))
            linhas.append(f"processor\t: {i}\nvendor_id\t: {fab}\nmodel name\t: {modelo}\nmicrocode\t: {microcode}\n")
        self.arq("/proc/cpuinfo", "\n".join(linhas))
        self.arq("/sys/devices/system/cpu/cpu0/cache/index3/size", "8192K")
        self.arq("/proc/stat", "cpu  1000 0 500 90000 200 0 10 0 0 0\n")

    def memoria(self, total_kb, disp_kb, swap_kb=0, swap_livre_kb=0):
        self.arq("/proc/meminfo", f"MemTotal: {total_kb} kB\nMemAvailable: {disp_kb} kB\nSwapTotal: {swap_kb} kB\n"
                                  f"SwapFree: {swap_livre_kb} kB\n")
        self.arq("/proc/uptime", "54321.00 100000.00")

    def hwmon(self, n, nome, device=None, **valores):
        base = f"/sys/class/hwmon/hwmon{n}"
        if device:
            self.link(base, device + f"/hwmon/hwmon{n}")
        self.arqs(base, name=nome, **valores)
        return base

    def pci(self, endereco, vendor, device, subv="0x0000", subd="0x0000", driver="", ponte="/sys/devices/pci0000:00",
            **extras):
        base = f"{ponte}/{endereco}"
        self.arqs(base, vendor=vendor, device=device, subsystem_vendor=subv, subsystem_device=subd, **extras)
        self.link(f"/sys/bus/pci/devices/{endereco}", base)
        if driver:
            self.link(base + "/driver", f"/sys/bus/pci/drivers/{driver}")
        return base

    def usb(self, porta, vid, pid, produto="", fabricante="", velocidade="12", classe="00",
            ponte="/sys/devices/pci0000:00/0000:00:14.0/usb1"):
        base = f"{ponte}/{porta}"
        self.arqs(base, idVendor=vid, idProduct=pid, speed=velocidade, bDeviceClass=classe,
                  **({"product": produto} if produto else {}), **({"manufacturer": fabricante} if fabricante else {}))
        self.link(f"/sys/bus/usb/devices/{porta}", base)
        return base

    def tela(self, card, conector, fab3, nome, largura, altura, cm_l, cm_a):
        base = f"/sys/class/drm/{card}-{conector}"
        self.arqs(base, status="connected", modes=f"{largura}x{altura}")
        self.arq(base + "/edid", edid(fab3, nome, largura, altura, cm_l, cm_a))

    def bateria(self, nome, **valores):
        self.arqs(f"/sys/class/power_supply/{nome}", type="Battery", present=1, **valores)

    def rede(self, interface, device, wifi=False, estado="up", velocidade=None):
        base = f"/sys/class/net/{interface}"
        self.link(base + "/device", device)
        self.arqs(base, operstate=estado, **({"speed": velocidade} if velocidade else {}))
        if wifi:
            self.pasta(base + "/wireless")


def edid(fab3, nome, largura, altura, cm_l, cm_a):
    e = bytearray(128)
    e[0:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    m = ((ord(fab3[0]) - 64) << 10) | ((ord(fab3[1]) - 64) << 5) | (ord(fab3[2]) - 64)
    e[8], e[9] = m >> 8, m & 0xFF
    e[21], e[22] = cm_l, cm_a
    e[54], e[55] = 0x3A, 0x02                    # relógio do primeiro modo (só para não ser zero)
    e[56], e[58] = largura & 0xFF, (largura >> 8) << 4
    e[59], e[61] = altura & 0xFF, (altura >> 8) << 4
    e[72:77] = b"\x00\x00\x00\xfc\x00"
    e[77:90] = (nome.encode()[:12] + b"\n").ljust(13, b" ")
    return bytes(e)


def disco_nvme(r, ctrl, dev, ponte, modelo, serial, fw, setores, temp, crit, alerta, ger="8.0 GT/s PCIe",
               ger_max="8.0 GT/s PCIe"):
    pci = r.pci(ponte.rsplit("/", 1)[1], "0x144d", "0xa808", ponte=ponte.rsplit("/", 1)[0],
                current_link_speed=ger, current_link_width=4, max_link_speed=ger_max, max_link_width=4)
    base = f"{pci}/nvme/{ctrl}"
    r.arqs(base, model=modelo, serial=serial, firmware_rev=fw)
    r.link(f"/sys/class/nvme/{ctrl}", base)
    r.link(f"{base}/device", pci)
    r.arqs(f"{base}/hwmon3", name="nvme", temp1_input=temp, temp1_crit=crit, temp1_max=alerta)
    r.link(f"/sys/block/{dev}", f"{base}/{dev}")
    r.arqs(f"{base}/{dev}", size=setores, removable=0)
    r.arq(f"{base}/{dev}/queue/rotational", 0)
    return base + "/" + dev


def particao(r, bloco, nome, setores):
    r.arqs(f"{bloco}/{nome}", partition=1, size=setores)


# ============================================================ réplica 1: ThinkPad T14 com Intel
def thinkpad(r):
    r.dmi(sys_vendor="LENOVO", product_name="20S0CTO1WW", product_version="ThinkPad T14 Gen 1",
          board_vendor="LENOVO", board_name="20S0CTO1WW", chassis_type=10, bios_vendor="LENOVO",
          bios_version="R1BET65W(1.34 )", bios_date="08/15/2023")
    r.cpu("Intel(R) Core(TM) i5-10210U CPU @ 1.60GHz", "GenuineIntel", 4, 8, 4200000, "intel_pstate", "powersave",
          "balance_power", "0xf8")
    r.arq("/sys/devices/system/cpu/intel_pstate/no_turbo", 0)
    r.arq("/sys/devices/system/cpu/cpu0/thermal_throttle/core_throttle_count", 3)
    r.memoria(16 * 1024 * 1024, 9 * 1024 * 1024, 4 * 1024 * 1024, 4 * 1024 * 1024)
    r.hwmon(0, "coretemp", temp1_label="Package id 0", temp1_input=58000, temp1_crit=100000,
            temp2_label="Core 0", temp2_input=55000, temp2_crit=100000)
    r.hwmon(1, "thinkpad", temp1_input=56000, fan1_input=2700)
    r.hwmon(2, "acpitz", temp1_input=50000)
    r.arqs("/sys/class/thermal/thermal_zone0", type="x86_pkg_temp", temp=58000)
    gpu = r.pci("0000:00:02.0", "0x8086", "0x9b41", "0x17aa", "0x22c0", "i915", boot_vga=1)
    r.link("/sys/class/drm/card0/device", gpu)
    r.arqs("/sys/class/drm/card0", gt_cur_freq_mhz=350, gt_max_freq_mhz=1100)
    r.tela("card0", "eDP-1", "LGD", "LP140WF9-SPE2", 1920, 1080, 31, 17)
    r.bateria("BAT0", manufacturer="SMP", model_name="5B10W13930", technology="Li-poly", energy_full=39200000,
              energy_full_design=50500000, energy_now=29790000, capacity=76, status="Discharging", cycle_count=412,
              power_now=7800000, charge_control_end_threshold=80)
    r.arqs("/sys/class/power_supply/AC", type="Mains", online=0)
    bloco = disco_nvme(r, "nvme0", "nvme0n1", "/sys/devices/pci0000:00/0000:00:1d.0/0000:04:00.0",
                       "SAMSUNG MZVLB512HBJQ-000L7", "S4ENNF0N123456", "5M2QEXF7", 1000215216, 41850, 84850, 81850)
    particao(r, bloco, "nvme0n1p1", 532480)
    particao(r, bloco, "nvme0n1p2", 999680000)
    r.arq("/proc/mounts", "/dev/nvme0n1p2 / ext4 rw,relatime 0 0\n/dev/nvme0n1p1 /boot/efi vfat rw 0 0\n")
    wifi = r.pci("0000:00:14.3", "0x8086", "0x02f0", "0x8086", "0x0034", "iwlwifi")
    r.rede("wlp0s20f3", wifi, wifi=True)
    eth = r.pci("0000:00:1f.6", "0x8086", "0x0d4f", "0x17aa", "0x22c0", "e1000e")
    r.rede("enp0s31f6", eth, estado="down", velocidade=-1)
    bt = r.usb("1-10", "8087", "0026", "AX201 Bluetooth")
    r.link("/sys/class/bluetooth/hci0/device", bt + "/1-10:1.0")
    r.usb("1-8", "04f2", "b6cb", "Integrated Camera", "Chicony Electronics Co.,Ltd.", "480")
    r.arq("/sys/class/video4linux/video0/name", "Integrated Camera: Integrated C")
    r.arq("/sys/class/video4linux/video1/name", "Integrated Camera: Integrated C")
    r.arq("/proc/bus/input/devices",
          'I: Bus=0011 Vendor=0001 Product=0001 Version=ab54\nN: Name="AT Translated Set 2 keyboard"\n'
          'P: Phys=isa0060/serio0/input0\nH: Handlers=sysrq kbd leds event3\n\n'
          'I: Bus=0011 Vendor=0002 Product=0007 Version=01b1\nN: Name="SynPS/2 Synaptics TouchPad"\n'
          'P: Phys=isa0060/serio1/input0\nH: Handlers=mouse0 event5\n\n'
          'I: Bus=0011 Vendor=0002 Product=000a Version=0000\nN: Name="TPPS/2 Elan TrackPoint"\n'
          'P: Phys=synaptics-pt/serio0/input0\nH: Handlers=mouse1 event6\n\n'
          'I: Bus=0003 Vendor=046d Product=405e Version=0111\nN: Name="Logitech M720 Triathlon"\n'
          'P: Phys=usb-0000:00:14.0-2/input2:1\nH: Handlers=mouse2 event7\n\n'
          'I: Bus=0019 Vendor=0000 Product=0001 Version=0000\nN: Name="Power Button"\n'
          'P: Phys=LNXPWRBN/button/input0\nH: Handlers=kbd event0\n')
    r.arqs("/sys/class/power_supply/hidpp_battery_0", type="Battery", scope="Device", present=1,
           model_name="M720 Triathlon Multi-Device Mouse", capacity=12, status="Discharging")
    r.arq("/proc/asound/cards", " 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n"
                                "                      HDA Intel PCH at 0xea230000 irq 155\n")
    r.arq("/proc/asound/card0/pcm0p/info", "name: ALC257 Analog\n")
    r.arq("/proc/asound/card0/pcm3p/info", "name: HDMI 0\n")
    r.arq("/journal.txt", "dez 20 10:00:00 t14 kernel: i915 0000:00:02.0: [drm] GPU HANG: ecode 9:1:85dffffb, in "
                          "firefox [2345]\n")


# ============================================================ réplica 2: notebook barato com eMMC (sem registro)
def barato(r):
    r.dmi(sys_vendor="Positivo Tecnologia SA", product_name="Motion C4500B", board_vendor="Positivo Tecnologia SA",
          board_name="C4500B", chassis_type=10, bios_vendor="American Megatrends Inc.", bios_version="C4500B.07",
          bios_date="11/02/2020")
    r.cpu("Intel(R) Celeron(R) N4020 CPU @ 1.10GHz", "GenuineIntel", 2, 2, 2800000, "intel_pstate", "powersave")
    r.memoria(4 * 1024 * 1024, 900 * 1024, 2 * 1024 * 1024, 1 * 1024 * 1024)
    r.hwmon(0, "acpitz", temp1_input=52000)
    gpu = r.pci("0000:00:02.0", "0x8086", "0x3185", "0x1ab8", "0x0201", "i915", boot_vga=1)
    r.link("/sys/class/drm/card0/device", gpu)
    r.tela("card0", "eDP-1", "BOE", "NT140WHM-N41", 1366, 768, 31, 17)
    r.bateria("BAT1", manufacturer="SDI", model_name="PS5011", technology="Li-ion", charge_full=3600000,
              charge_full_design=4800000, capacity=55, status="Charging")
    host = "/sys/devices/pci0000:00/0000:00:1c.0/mmc_host/mmc0/mmc0:0001"
    r.arqs(host, type="MMC", name="DA4064", serial="0x4b1a33f2", fwrev="0x8", life_time="0x02 0x04",
           pre_eol_info="0x01")
    r.link("/sys/block/mmcblk0", host + "/block/mmcblk0")
    r.link(host + "/block/mmcblk0/device", host)
    r.arqs(host + "/block/mmcblk0", size=122142720, removable=0)
    r.arq(host + "/block/mmcblk0/queue/rotational", 0)
    particao(r, r.raiz and host + "/block/mmcblk0", "mmcblk0p1", 1048576)
    particao(r, host + "/block/mmcblk0", "mmcblk0p2", 121000000)
    for extra in ("mmcblk0boot0", "mmcblk0boot1", "mmcblk0rpmb"):
        r.link(f"/sys/block/{extra}", host + f"/block/mmcblk0/{extra}")
        r.arqs(host + f"/block/mmcblk0/{extra}", size=8192)
    sd = "/sys/devices/pci0000:00/0000:00:1c.0/mmc_host/mmc1/mmc1:aaaa"
    r.arqs(sd, type="SD", name="SD32G", serial="0x1234")
    r.link("/sys/block/mmcblk1", sd + "/block/mmcblk1")
    r.link(sd + "/block/mmcblk1/device", sd)
    r.arqs(sd + "/block/mmcblk1", size=62521344, removable=1)
    r.arq(sd + "/block/mmcblk1/queue/rotational", 0)
    r.arq("/proc/mounts", "/dev/mmcblk0p2 / ext4 rw 0 0\n/dev/mmcblk1 /media/cartao vfat rw 0 0\n")
    r.arq("/udev-dmi.txt", "MEMORY_ARRAY_MAX_CAPACITY=8589934592\nMEMORY_DEVICE_0_LOCATOR=Controller0-ChannelA\n"
                           "MEMORY_DEVICE_0_BANK_LOCATOR=BANK 0\nMEMORY_DEVICE_0_SIZE=4294967296\n"
                           "MEMORY_DEVICE_0_TYPE=LPDDR4\nMEMORY_DEVICE_0_SPEED_MTS=2400\n"
                           "MEMORY_DEVICE_0_CONFIGURED_SPEED_MTS=2400\nMEMORY_DEVICE_0_MANUFACTURER=Micron\n"
                           "MEMORY_DEVICE_0_PART_NUMBER=MT53D512M32D2DS-046\n")
    wifi = r.pci("0000:01:00.0", "0x10ec", "0xb723", "0x10ec", "0xb723", "rtw88_8723be")
    r.rede("wlo1", wifi, wifi=True)
    r.arq("/proc/bus/input/devices", 'N: Name="Elan Touchpad"\n')
    # sem journal.txt: imita um sistema que não deixa ler o registro do kernel


# ============================================================ réplica 3: PC de mesa antigo, HD + SSD + pendrive
def desktop(r):
    r.dmi(sys_vendor="System manufacturer", product_name="System Product Name", board_vendor="ASUSTeK COMPUTER INC.",
          board_name="PRIME B460M-A", chassis_type=3, bios_vendor="American Megatrends Inc.", bios_version="1401",
          bios_date="06/21/2021")
    r.cpu("Intel(R) Core(TM) i5-10400 CPU @ 2.90GHz", "GenuineIntel", 6, 12, 4300000, "intel_pstate", "powersave",
          "balance_performance")
    r.memoria(12 * 1024 * 1024, 5 * 1024 * 1024)
    r.hwmon(0, "coretemp", temp1_label="Package id 0", temp1_input=47000, temp1_crit=100000)
    r.hwmon(1, "nct6798", temp1_input=32000, temp2_input=40000, fan1_input=820, fan2_input=1150, fan3_input=0)
    # placa AMD dedicada, com o monitor
    amd = r.pci("0000:01:00.0", "0x1002", "0x73ff", "0x1da2", "0xe445", "amdgpu", boot_vga=1,
                mem_info_vram_total=8 * 1024 ** 3, mem_info_vram_used=800 * 1024 ** 2, gpu_busy_percent=2,
                pp_dpm_sclk="0: 500Mhz *\n1: 2491Mhz\n", current_link_speed="16.0 GT/s PCIe", current_link_width=8,
                max_link_speed="16.0 GT/s PCIe", max_link_width=8)
    r.link("/sys/class/drm/card0/device", amd)
    r.arqs(amd + "/hwmon/hwmon4", name="amdgpu", temp1_label="edge", temp1_input=45000, temp1_crit=100000,
           temp2_label="junction", temp2_input=52000, temp2_crit=110000, fan1_input=0, power1_average=9000000,
           power1_cap=100000000)
    r.link("/sys/class/hwmon/hwmon4", amd + "/hwmon/hwmon4")
    r.tela("card0", "DP-1", "GSM", "LG ULTRAGEAR", 2560, 1440, 60, 34)
    # NVIDIA antiga com o driver livre (nouveau), sem monitor
    nv = r.pci("0000:02:00.0", "0x10de", "0x1381", "0x1462", "0x8a9e", "nouveau", boot_vga=0)
    r.link("/sys/class/drm/card1/device", nv)
    r.arqs(nv + "/hwmon/hwmon5", name="nouveau", temp1_input=38000, temp1_crit=100000, fan1_input=1100)
    r.link("/sys/class/hwmon/hwmon5", nv + "/hwmon/hwmon5")
    # discos SATA e pendrive
    ata = "/sys/devices/pci0000:00/0000:00:17.0"
    for n, dev, fab, modelo, rot, setores in ((1, "sda", "ATA", "ST1000DM010-2EP102", 1, 1953525168),
                                               (2, "sdb", "ATA", "KINGSTON SA400S37240G", 0, 468862128)):
        base = f"{ata}/ata{n}/host{n - 1}/target{n - 1}:0:0/{n - 1}:0:0:0"
        r.arqs(base, vendor=fab, model=modelo, rev="CC43" if rot else "S3E00100")
        r.link(f"/sys/block/{dev}", base + f"/block/{dev}")
        r.link(base + f"/block/{dev}/device", base)
        r.arqs(base + f"/block/{dev}", size=setores, removable=0)
        r.arq(base + f"/block/{dev}/queue/rotational", rot)
        particao(r, base + f"/block/{dev}", f"{dev}1", setores - 2048)
        r.arqs(f"/sys/class/ata_link/link{n}", sata_spd="3.0 Gbps" if n == 1 else "6.0 Gbps",
               hw_sata_spd_limit="6.0 Gbps")
    r.arqs(f"{ata}/ata1/host0/target0:0:0/0:0:0:0/hwmon/hwmon6", name="drivetemp", temp1_input=36000,
           temp1_crit=60000, temp1_max=55000)
    r.link("/sys/class/hwmon/hwmon6", f"{ata}/ata1/host0/target0:0:0/0:0:0:0/hwmon/hwmon6")
    pen = "/sys/devices/pci0000:00/0000:00:14.0/usb1/1-3/1-3:1.0/host2/target2:0:0/2:0:0:0"
    r.arqs(pen, vendor="SanDisk", model="Cruzer Blade", rev="1.00")
    r.link("/sys/block/sdc", pen + "/block/sdc")
    r.link(pen + "/block/sdc/device", pen)
    r.arqs(pen + "/block/sdc", size=60063744, removable=1)
    r.arq(pen + "/block/sdc/queue/rotational", 0)
    r.usb("1-3", "0781", "5567", "Cruzer Blade", "SanDisk", "480")
    r.arq("/proc/mounts", "/dev/sdb1 / ext4 rw 0 0\n/dev/sda1 /dados ext4 ro,relatime 0 0\n"
                          "/dev/sdc /media/pen vfat rw 0 0\n")
    r.arq("/sys/fs/ext4/sda1/errors_count", 3)
    r.arq("/udev-dmi.txt", "MEMORY_ARRAY_MAX_CAPACITY=137438953472\n"
                           "MEMORY_DEVICE_0_LOCATOR=DIMM_A1\nMEMORY_DEVICE_0_BANK_LOCATOR=BANK 0\n"
                           "MEMORY_DEVICE_0_SIZE=8589934592\nMEMORY_DEVICE_0_TYPE=DDR4\nMEMORY_DEVICE_0_SPEED_MTS=2666\n"
                           "MEMORY_DEVICE_0_CONFIGURED_SPEED_MTS=2133\nMEMORY_DEVICE_0_MANUFACTURER=Kingston\n"
                           "MEMORY_DEVICE_0_PART_NUMBER=KVR26N19S8/8\n"
                           "MEMORY_DEVICE_1_LOCATOR=DIMM_A2\nMEMORY_DEVICE_1_BANK_LOCATOR=BANK 1\n"
                           "MEMORY_DEVICE_1_SIZE=4294967296\nMEMORY_DEVICE_1_TYPE=DDR4\nMEMORY_DEVICE_1_SPEED_MTS=2400\n"
                           "MEMORY_DEVICE_1_CONFIGURED_SPEED_MTS=2133\nMEMORY_DEVICE_1_MANUFACTURER=Crucial\n"
                           "MEMORY_DEVICE_1_PART_NUMBER=CT4G4DFS824A\n"
                           "MEMORY_DEVICE_2_LOCATOR=DIMM_B1\nMEMORY_DEVICE_2_PRESENT=0\n"
                           "MEMORY_DEVICE_3_LOCATOR=DIMM_B2\nMEMORY_DEVICE_3_PRESENT=0\n")
    eth = r.pci("0000:00:1f.6", "0x8086", "0x0d55", "0x1043", "0x8672", "e1000e")
    r.rede("eno1", eth, velocidade=100)
    r.arq("/proc/asound/cards", " 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n"
                                " 1 [HDMI           ]: HDA-Intel - HDA ATI HDMI\n")
    r.arq("/proc/asound/card0/pcm0p/info", "name: ALC887-VD Analog\n")
    r.arq("/proc/asound/card1/pcm3p/info", "name: HDMI 0\n")
    r.arq("/journal.txt",
          "dez 26 21:00:01 pc kernel: ata1.00: failed command: READ FPDMA QUEUED\n"
          "dez 26 21:00:01 pc kernel: blk_update_request: I/O error, dev sda, sector 12345 op 0x0:(READ)\n"
          "dez 26 21:00:02 pc kernel: sd 0:0:0:0: [sda] tag#3 Add. Sense: Unrecovered read error - auto "
          "reallocate failed\n"
          "dez 27 18:00:00 pc kernel: Out of memory: Killed process 4321 (chrome) total-vm:9000000kB\n")


REPLICAS = {"thinkpad-t14-intel": thinkpad, "notebook-barato-emmc": barato, "pc-mesa-hd-ssd-amd-nouveau": desktop}


def montar(destino=None):
    destino = destino or tempfile.mkdtemp(prefix="ccfh-replicas-")
    pastas = {}
    for nome, f in REPLICAS.items():
        raiz = os.path.join(destino, nome)
        shutil.rmtree(raiz, ignore_errors=True)
        f(Replica(raiz))
        pastas[nome] = raiz
    return pastas


if __name__ == "__main__":
    pastas = montar()
    if "--montar" in sys.argv:
        for nome, raiz in pastas.items():
            print(nome, raiz)
        sys.exit(0)
    for nome, raiz in pastas.items():
        print(f"\n\n############################ {nome}")
        env = dict(os.environ, CCFH_RAIZ=raiz)
        for modulo in ("saude_discos.py", "saude_componentes.py"):
            r = subprocess.run([sys.executable, os.path.join(APP, modulo)], env=env, capture_output=True, text=True)
            print(r.stdout)
            if r.returncode or "Traceback" in r.stderr:
                print("ERRO:", r.stderr[-3000:])
