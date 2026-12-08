# Smart Photo Studio

Smart Photo Studio adalah aplikasi desktop offline berbasis Python dan PySide6 untuk menyortir, memulihkan dengan AI, mengedit, dan mengekspor foto. Pemrosesan foto dilakukan secara lokal di komputer Anda.

## Fitur utama

- **All-in-One AI Sorter** — analisis kualitas foto dan sortir otomatis ke kategori yang sesuai.
- **Sortir Manual** — tinjau dan pindahkan foto dalam mode layar penuh, dengan dukungan Xbox Gamepad.
- **Darkroom Studio** — editor foto non-destruktif dengan pratinjau real-time, tampilan Before/After, penyesuaian, dan filter.
- **Duplicate Cleaner** — temukan dan kelola foto duplikat.
- **Batch Export & Watermark** — ubah ukuran, tambahkan watermark teks atau logo, dan ekspor banyak foto ke JPG, PNG, atau WebP.
- **System Hardware Monitor** — lihat informasi penggunaan perangkat saat aplikasi berjalan.

## Cara Download & Instalasi Mudah

### Opsi 1 — Langsung Pakai (Tanpa Install Python)

1. Buka [GitHub Releases](https://github.com/aliftegar0443/SmartPhotoStudio/releases).
2. Unduh `SmartPhotoStudio-Setup-v1.0.exe`, jalankan, lalu ikuti Setup Wizard; atau unduh `SmartPhotoStudio-Windows-x64.zip`, ekstrak seluruh folder, lalu jalankan `Smart Photo Studio.exe`.
3. Versi rilis tidak memerlukan instalasi Python. Untuk ZIP, jangan pindahkan file `.exe` terpisah dari file pendukungnya.

### Opsi 2 — Via Source Code (1 Klik Otomatis)

1. Klik **Code → Download ZIP** di halaman repository, lalu ekstrak.
2. Pastikan Python 3.10 atau lebih baru tersedia di `PATH`.
3. Klik dua kali `install.bat`. Skrip membuat `venv`, memasang dependensi, membuat shortcut Desktop, lalu menjalankan aplikasi.

## Menjalankan secara manual dari source

Persyaratan: Windows dan Python 3.10 atau lebih baru.

```powershell
git clone https://github.com/aliftegar0443/SmartPhotoStudio.git
cd SmartPhotoStudio
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

Jika PowerShell tidak mengizinkan aktivasi environment, jalankan perintah dengan interpreter virtual environment:

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe main.py
```

## Membangun paket rilis Windows

```powershell
python build_release.py
```

Skrip membangun folder aplikasi dengan PyInstaller (`--noconsole`, `--onedir`) dan membuat `dist/SmartPhotoStudio-Windows-x64.zip`.

Untuk membuat ZIP dan Setup Wizard Inno Setup (`ISCC.exe` harus terpasang):

```powershell
python build_installer.py
```

Jika Inno Setup tidak ditemukan, skrip tetap menghasilkan ZIP dan menampilkan lokasinya.

## Privasi

Foto sumber, riwayat aplikasi, database lokal, dan hasil build tidak perlu dimasukkan ke repository. Folder data lokal serta file database dikecualikan melalui `.gitignore`. Periksa daftar file yang akan diunggah sebelum menjadikan repository publik.
