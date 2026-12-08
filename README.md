# Smart Photo Studio

Smart Photo Studio adalah aplikasi desktop offline berbasis Python dan PySide6 untuk menyortir, memulihkan dengan AI, mengedit, dan mengekspor foto. Pemrosesan foto dilakukan secara lokal di komputer Anda.

## Fitur utama

- **All-in-One AI Sorter** — analisis kualitas foto dan sortir otomatis ke kategori yang sesuai.
- **Sortir Manual** — tinjau dan pindahkan foto dalam mode layar penuh, dengan dukungan Xbox Gamepad.
- **Darkroom Studio** — editor foto non-destruktif dengan pratinjau real-time, tampilan Before/After, penyesuaian, dan filter.
- **Duplicate Cleaner** — temukan dan kelola foto duplikat.
- **Batch Export & Watermark** — ubah ukuran, tambahkan watermark teks atau logo, dan ekspor banyak foto ke JPG, PNG, atau WebP.
- **System Hardware Monitor** — lihat informasi penggunaan perangkat saat aplikasi berjalan.

## Menjalankan dari source code

Persyaratan: Windows dan Python 3.10 atau lebih baru.

```powershell
git clone <URL-repository> smart-photo-studio
cd smart-photo-studio
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

Jika PowerShell tidak mengizinkan aktivasi environment, jalankan Python dari environment secara langsung:

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe main.py
```

## Mengunduh untuk pengguna umum

1. Buka bagian **Releases** pada halaman GitHub proyek.
2. Unduh `SmartPhotoStudio-Windows-x64.zip` dan ekstrak seluruh isinya ke folder pilihan.
3. Jalankan `Smart Photo Studio.exe` dari folder hasil ekstraksi. Jangan memindahkan `.exe` secara terpisah dari file pendukung di folder tersebut.

Jika rilis menyediakan file `.exe` installer, unduh dan jalankan installer tersebut, lalu buka Smart Photo Studio dari shortcut yang dibuat. Tidak diperlukan instalasi Python untuk menggunakan versi rilis.

## Membuat paket rilis Windows

Pasang dependensi proyek, termasuk PyInstaller, kemudian jalankan:

```powershell
python package_release.py
```

Skrip akan membangun aplikasi dengan PyInstaller dan membuat arsip `dist/SmartPhotoStudio-Windows-x64.zip`. Folder aplikasi `dist/Smart Photo Studio` ikut disertakan di dalam arsip.

## Privasi

Foto sumber, riwayat aplikasi, database lokal, dan hasil build tidak perlu dimasukkan ke repository. Folder data lokal serta file database dikecualikan melalui `.gitignore`. Periksa daftar file yang akan diunggah sebelum menjadikan repository publik.
