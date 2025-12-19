# E-Learning Platform

Platform pembelajaran online modern dengan UI mirip Google Classroom, menggunakan Flask dan Auth0 untuk autentikasi.

## Fitur

- **Role-based Access**: Admin, Dosen, dan Student
- **Course Management**: Buat dan kelola kelas
- **Assignment System**: Buat tugas, submit, dan grading
- **Material Sharing**: Upload dan download materi pembelajaran
- **Announcements**: Pengumuman di kelas
- **Task Progress Tracking**: Tracking progress tugas untuk student
- **Auth0 Integration**: Login menggunakan Auth0

## Tech Stack

- Flask (Python web framework)
- SQLite (Database)
- Auth0 (Authentication)
- Bootstrap 5 (UI Framework)
- Gunicorn (Production WSGI server)

## Setup Lokal

1. Clone repository
```bash
git clone <repository-url>
cd perpustakaan_complete
```

2. Install dependencies
```bash
pip install -r requirements.txt
```

3. Setup environment variables
Buat file `.env` dengan konfigurasi berikut:
```
AUTH0_DOMAIN=your-domain.auth0.com
AUTH0_CLIENT_ID=your_client_id
AUTH0_CLIENT_SECRET=your_client_secret
AUTH0_CALLBACK_URL=http://localhost:5000/callback
APP_SECRET=your_secret_key_here
```

4. Run aplikasi
```bash
python app.py
```

Aplikasi akan berjalan di `http://localhost:5000`

## Deploy ke Railway

### Opsi 1: Menggunakan Dockerfile (Recommended)

1. Pastikan Dockerfile ada di root project
2. Di Railway Dashboard:
   - Settings → Build → Builder: **Dockerfile**
   - Settings → Deploy → Start Command: (kosongkan, gunakan CMD dari Dockerfile)

3. Set Environment Variables di Railway:
   - `AUTH0_DOMAIN`
   - `AUTH0_CLIENT_ID`
   - `AUTH0_CLIENT_SECRET`
   - `AUTH0_CALLBACK_URL` (gunakan URL Railway Anda)
   - `APP_SECRET`
   - `PORT` (otomatis diset oleh Railway)

### Opsi 2: Menggunakan Railpack/Nixpacks

Jika Railway menggunakan Railpack/Nixpacks:

1. File `runtime.txt` sudah diset ke Python 3.11.9
2. File `Procfile` sudah dikonfigurasi
3. File `nixpacks.toml` sudah dikonfigurasi

**Catatan**: Jika masih error dengan Python 3.13, pastikan:
- File `runtime.txt` ada dan berisi `python-3.11.9`
- Atau paksa Railway menggunakan Dockerfile (Opsi 1)

### Troubleshooting Railway Deploy

**Error: Python 3.13 not found**
- Solusi: Pastikan Railway menggunakan Dockerfile, bukan Railpack
- Atau pastikan file `runtime.txt` ada dengan Python 3.11

**Error: main:app not found**
- Solusi: Aplikasi menggunakan `app:app`, bukan `main:app`
- File `Procfile` dan `nixpacks.toml` sudah dikonfigurasi dengan benar

**Error: PORT not set**
- Solusi: Railway otomatis set PORT, Dockerfile sudah menggunakan `${PORT:-5000}`

## Konfigurasi Auth0

1. Buat aplikasi di Auth0 Dashboard
2. Set Allowed Callback URLs: `https://your-railway-app.railway.app/callback`
3. Set Allowed Logout URLs: `https://your-railway-app.railway.app`
4. Set Allowed Web Origins: `https://your-railway-app.railway.app`
5. Buat Rule di Auth0 untuk menambahkan role ke token:
```javascript
function (user, context, callback) {
  const namespace = 'https://elearning.com/';
  const role = user.app_metadata?.role || user.user_metadata?.role || 'student';
  context.idToken[namespace + 'role'] = role;
  context.accessToken[namespace + 'role'] = role;
  callback(null, user, context);
}
```

## Database

Database SQLite akan dibuat otomatis saat pertama kali aplikasi dijalankan. Schema ada di `db.py`.

## File Structure

```
├── app.py                 # Main Flask application
├── db.py                  # Database configuration
├── requirements.txt       # Python dependencies
├── Dockerfile            # Docker configuration
├── Procfile              # Railway/Nixpacks config
├── runtime.txt           # Python version for Railway
├── nixpacks.toml         # Nixpacks configuration
├── templates/            # HTML templates
│   ├── base.html
│   ├── student_dashboard.html
│   ├── dosen_dashboard.html
│   ├── admin_dashboard.html
│   └── ...
└── static/               # Static files
    └── uploads/          # Uploaded files
```

## License

MIT
