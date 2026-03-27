const express = require('express');
const app = express();

// Middleware
app.use(express.json());
app.use(express.urlencoded({ extended: true }));
app.set('view engine', 'ejs');

let todos = [];

function _resetForTests() {
  todos = [];
}

app.get('/', (req, res) => {
  try {
    res.render('index', { todos });
  } catch (error) {
    console.error(error);
    res.status(500).send('Internal Server Error');
  }
});

app.post('/add', (req, res) => {
  try {
    const task = (req.body.task || '').trim();
    if (task) {
      todos.push({ id: Date.now(), task });
    }
    res.redirect('/');
  } catch (error) {
    console.error(error);
    res.status(500).send('Internal Server Error');
  }
});

app.post('/delete/:id', (req, res) => {
  try {
    const todoId = parseInt(req.params.id, 10);
    todos = todos.filter(todo => todo.id !== todoId);
    res.redirect('/');
  } catch (error) {
    console.error(error);
    res.status(500).send('Internal Server Error');
  }
});

module.exports = app;
module.exports._resetForTests = _resetForTests;

if (require.main === module) {
  const PORT = process.env.PORT || 3000;
  app.listen(PORT, () => {
    console.log(`Server is running on http://localhost:${PORT}`);
  });
}