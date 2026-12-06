-- xShop 앱 v2의 표와 기본 상품. 앱이 시작할 때 쓰기 DB에 실행한다. 여러 번 실행해도 결과가 같다.
CREATE TABLE IF NOT EXISTS products (
  id INT PRIMARY KEY,
  name VARCHAR(50) NOT NULL,
  price INT NOT NULL
) DEFAULT CHARSET=utf8mb4;

INSERT IGNORE INTO products (id, name, price) VALUES
  (1, '운동화', 59000),
  (2, '가방', 89000),
  (3, '모자', 19000),
  (4, '벨트', 25000),
  (5, '양말', 5000);

CREATE TABLE IF NOT EXISTS orders (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(50) NOT NULL,
  product_id INT NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  KEY by_user (username)
) DEFAULT CHARSET=utf8mb4;
