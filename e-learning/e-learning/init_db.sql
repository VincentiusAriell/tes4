
PRAGMA foreign_keys = ON;

DROP TABLE IF EXISTS borrowings;
DROP TABLE IF EXISTS books;
DROP TABLE IF EXISTS users;

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  name TEXT,
  picture TEXT,
  role TEXT DEFAULT 'user',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS books (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  author TEXT,
  year INTEGER,
  quantity INTEGER DEFAULT 1,
  available INTEGER DEFAULT 1,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS borrowings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  book_id INTEGER NOT NULL,
  borrow_date TEXT NOT NULL,
  due_date TEXT,
  return_date TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (book_id) REFERENCES books(id) ON DELETE CASCADE
);
-- Skema untuk tabel ratings
CREATE TABLE IF NOT EXISTS ratings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  book_id INTEGER NOT NULL,
  score INTEGER NOT NULL, -- Nilai rating 1-5
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(user_id, book_id), -- Memastikan satu pengguna hanya bisa memberi satu rating per buku
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (book_id) REFERENCES books(id) ON DELETE CASCADE
);

INSERT OR IGNORE INTO users (email, name, role) VALUES ('admin@example.com', 'Admin', 'admin');
INSERT OR IGNORE INTO users (email, name, role) VALUES ('manager@example.com', 'Manager', 'manager');
INSERT OR IGNORE INTO users (email, name, role) VALUES ('user@example.com', 'User Biasa', 'user');

INSERT OR IGNORE INTO books (title, author, year, quantity, available) VALUES ('Filosofi Teras','Henry Manampiring',2019,10,10);
INSERT OR IGNORE INTO books (title, author, year, quantity, available) VALUES ('Sapiens','Yuval Noah Harari',2011,5,5);
