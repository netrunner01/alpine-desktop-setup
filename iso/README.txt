Alpine Desktop Setup 3.1.0 for Alpine v3.24, x86_64 or x86 (32-bit, LXQt and JWM Ultralight). A test or unofficial build says so on the installer's first screen.
Authenticate the initial ISO through a trusted distribution channel before use.

Graphical installer
Choose a desktop and wait for the installation to finish. The installer
tries to eject the disc before the first restart. Remove USB media manually.
If the disc stays in the drive, remove it when prompted. Keep the network
connected until the graphical login appears. JWM uses ALSA and iwd on both
architectures. It keeps wired DHCP and transfers installer Wi-Fi to iwd.

Text installation
1. Install Alpine with its own installer. You choose the disk; nothing here does.

   setup-alpine

2. Restart into the installed system and log in as root. Keep this medium in
   the drive. Mount it read-only (it does not stay mounted by itself):

   mkdir -p /media/cdrom
   mount -o ro /dev/sr0 /media/cdrom

   (/dev/sr0 is the usual optical drive; use your actual trusted medium.)

3. Run one command, naming the desktop you want: xfce, lxqt, openbox, mate or jwm.
   XFCE, LXQt and Openbox Lite are meant for older computers with little
   memory; MATE is meant for more capable ones. The 32-bit medium offers lxqt
   and jwm. Desktop packages need a working network connection.

   sh /media/cdrom/desktop/desktop-media.sh setup openbox

   It installs the verification tools from the signed packages on this medium,
   copies the verified setup files to /opt/alpine-desktop, installs Alpine's own
   desktop packages and configures the desktop. Desktop packages are downloaded
   from Alpine's signed repositories, so a working network connection is needed.
   If your network interface is not found automatically, add its name:

   sh /media/cdrom/desktop/desktop-media.sh setup openbox eth0

4. Read the final lines it prints. "system setup finished. Nothing failed."
   means it worked; status 42 only means the computer still needs restarting.
   If it stopped or failed, the message says which step, and the command is
   safe to run again.

5. Restart the computer and log in at the graphical login screen. Sound and the
   desktop are already set up for every ordinary user; there is no per-user step.

6. For JWM, use Network in the Settings menu for Wi-Fi. Skip the rest of
   this step. For other desktops, hand networking to the desktop network
   icon if you need Wi-Fi.
   Wired networking keeps working without this. At this computer's own keyboard
   (never over SSH), log in as root on a text console and run the command that
   step 3 printed, for example:

   sh /usr/local/lib/alpine-desktop/network.sh activate eth0

   Automatic recovery from power loss during this hand-over is not supported.

Nothing is forced: signatures are always checked, existing custom settings are
left alone and reported, and no disk layout is changed. The individual steps
remain available (desktop-media inspect | offline | online) for troubleshooting.
Missing signed desktop packages means fully offline completion is UNVERIFIED.
A build labeled TEST_ONLY or UNOFFICIAL is not a published release.
