-- xShop 앱 v1의 표와 기본 상품. 여러 번 실행해도 결과가 같다(CREATE TABLE IF NOT EXISTS, INSERT IGNORE).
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
