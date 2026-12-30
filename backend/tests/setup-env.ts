// Unit tests never touch a real database or SMS provider; quiet the request log.
process.env.NODE_ENV = 'test';
