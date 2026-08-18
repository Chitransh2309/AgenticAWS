const express = require("express");
const cors = require("cors");

const app = express();
app.use(cors());

app.get("/", (req, res) => {
  res.json({ message: "Agentic AWS sample backend is running", time: new Date().toISOString() });
});

app.get("/api/hello", (req, res) => {
  res.json({ message: "Hello from the backend!", time: new Date().toISOString() });
});

// Elastic Beanstalk's Node.js platform sets PORT for you; 8080 matches its default.
const port = process.env.PORT || 8080;
app.listen(port, () => {
  console.log(`Sample backend listening on port ${port}`);
});
