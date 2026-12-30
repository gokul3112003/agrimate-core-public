if (!process.env.PG_TEST_URL) {
    throw new Error('PG_TEST_URL is not set: these tests wipe that database, so they never pick one themselves');
}
process.env.DATABASE_URL = process.env.PG_TEST_URL;
process.env.NODE_ENV = 'test';
