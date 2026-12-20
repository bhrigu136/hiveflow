(() => {
  const get = selector => document.querySelector('#demo ' + selector);
  const stages = ['Pending', 'In progress', 'Completed'];
  const form = get('form');
  const input = get('#title');
  const lanes = get('#lanes');
  let tasks;

  function element(tag, value, parent) {
    const node = document.createElement(tag);
    node.textContent = value;
    parent.append(node);
    return node;
  }

  function showNotes(open) {
    lanes.hidden = open;
    get('article').hidden = !open;
    get('#board').setAttribute('aria-pressed', String(!open));
    get('#notes').setAttribute('aria-pressed', String(open));
    form.hidden = true;
  }

  function render(message) {
    showNotes(false);
    lanes.replaceChildren();
    stages.forEach((stage, index) => {
      const group = tasks.filter(task => task.stage === index);
      const lane = element('section', '', lanes);
      const heading = element('h3', stage, lane);
      element('small', group.length, heading);
      if (!group.length) element('p', 'No tasks here yet', lane);
      group.forEach(task => {
        const card = element('div', '', lane);
        const label = element('small', task.priority, card);
        label.className = task.priority;
        element('h4', task.title, card);
        const row = element('div', '', card);
        const person = element('span', task.owner, row);
        person.dataset.initial = task.owner[0];
        const next = (index + 1) % stages.length;
        const move = element('button', ['Start →', 'Finish ✓', '↺ Reopen'][index], row);
        move.setAttribute('aria-label', move.textContent + ' ' + task.title);
        move.onclick = () => {
          task.stage = next;
          render(task.title + ' moved to ' + stages[next] + '.');
          lanes.children[next].querySelectorAll('button')[tasks.filter(
            t => t.stage === next).indexOf(task)].focus();
        };
      });
    });
    get('output').textContent = tasks.filter(t => t.stage === 2).length + ' of ' + tasks.length + ' completed';
    get('[role=status]').textContent = message;
  }

  const sample = get('#sample');
  const scenarios = [
    {
      review: 'Launch review',
      summary: get('article p').textContent,
      actions: ['Check mobile layout', 'Draft launch announcement']
    },
    {
      review: 'Kickoff recap',
      summary: 'The client agreed to a weekly review. Maya will share the brief and Leo will schedule the first check-in.',
      actions: ['Share the brief', 'Schedule first check-in'],
      titles: ['Confirm success criteria', 'Collect brand files', 'Map milestones',
        'Prepare welcome pack', 'Sign agreement', 'Hold kickoff']
    },
    {
      review: 'Release review',
      summary: 'The beta is complete. Maya will verify the final build and Leo will publish the release notes.',
      actions: ['Verify final build', 'Publish release notes'],
      titles: ['Review open issues', 'Update help center', 'Check accessibility',
        'Test upgrade path', 'Close beta', 'Collect feedback']
    }
  ];
  sample.onchange = reset;
  document.querySelectorAll('[data-scenario]').forEach(link => {
    link.onclick = () => {
      sample.selectedIndex = Number(link.dataset.scenario);
      reset();
      showNotes(true);
      get('[role=status]').textContent = 'Create the two sample tasks, then start one on the board.';
    };
  });
  function reset() {
    const scenario = scenarios[sample.selectedIndex];
    get('h2').textContent = sample.value;
    get('article h3').textContent = scenario.review;
    get('article p').textContent = scenario.summary;
    tasks = [
      ['Design the brand kit', 'Maya', 'High', 0],
      ['Write homepage copy', 'Leo', 'Medium', 0],
      ['Build portfolio page', 'Aria', 'Medium', 1],
      ['Edit team portraits', 'Maya', 'Low', 1],
      ['Choose studio name', 'Leo', 'Low', 2],
      ['Register domain', 'Aria', 'High', 2]
    ].map(([title, owner, priority, stage], i) => ({
      title: scenario.titles?.[i] ?? title, owner, priority, stage
    }));
    form.reset();
    input.setCustomValidity('');
    get('#convert').disabled = false;
    get('#convert').textContent = 'Create 2 tasks from notes';
    render('Move a task or open Meeting notes to add action items.');
  }

  get('#reset').onclick = reset;
  get('#board').onclick = () => showNotes(false);
  get('#notes').onclick = () => showNotes(true);
  get('#convert').onclick = event => {
    const [first, second] = scenarios[sample.selectedIndex].actions;
    tasks.unshift(
      {title: first, owner: 'Maya', priority: 'High', stage: 0},
      {title: second, owner: 'Leo', priority: 'Medium', stage: 0}
    );
    event.currentTarget.disabled = true;
    event.currentTarget.textContent = 'Tasks already created';
    render('Two tasks added to Pending for Maya and Leo.');
    get('#board').focus();
  };
  get('#add').onclick = () => {
    showNotes(false);
    form.hidden = false;
    input.focus();
  };
  get('#cancel').onclick = () => {
    form.hidden = true;
    get('#add').focus();
  };
  input.oninput = () => input.setCustomValidity(input.value.trim() ? '' : 'Enter a task name.');
  form.onsubmit = event => {
    event.preventDefault();
    if (!input.value.trim()) return;
    tasks.unshift({title: input.value.trim(), stage: 0, owner: 'You', priority: 'Medium'});
    form.reset();
    render('Your sample task was added to Pending.');
    get('#add').focus();
  };
  reset();
})();
