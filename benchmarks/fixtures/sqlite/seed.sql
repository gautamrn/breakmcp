CREATE TABLE authors (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  country TEXT NOT NULL
);
CREATE TABLE books (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  author_id INTEGER NOT NULL REFERENCES authors(id),
  genre TEXT NOT NULL,
  price REAL NOT NULL,
  stock INTEGER NOT NULL
);
CREATE TABLE orders (
  id INTEGER PRIMARY KEY,
  book_id INTEGER NOT NULL REFERENCES books(id),
  customer TEXT NOT NULL,
  quantity INTEGER NOT NULL,
  status TEXT NOT NULL
);

INSERT INTO authors VALUES
  (1, 'Mara Ellison', 'Canada'),
  (2, 'Tomas Varga', 'Hungary'),
  (3, 'Keiko Arai', 'Japan');

INSERT INTO books VALUES
  (101, 'Harbor Lights', 1, 'fiction', 18.5, 12),
  (102, 'The Quiet Orchard', 1, 'fiction', 22.0, 4),
  (103, 'Bridges of Iron', 2, 'history', 31.0, 7),
  (104, 'Salt and Cedar', 3, 'cooking', 26.5, 0),
  (105, 'Night Trains', 2, 'travel', 15.0, 20);

INSERT INTO orders VALUES
  (5001, 101, 'Lena Ford', 2, 'shipped'),
  (5002, 103, 'Omar Haddad', 1, 'pending'),
  (5003, 105, 'Lena Ford', 3, 'cancelled'),
  (5004, 102, 'Ruth Abebe', 1, 'pending');
