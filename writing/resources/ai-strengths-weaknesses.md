# What AI is good at vs. bad at — v1

> Story-specific passages in this file were removed or replaced with bracketed placeholders.

This doc is for when we design or change the system. Not an everyday doc.
When a design gives an AI a job, look the job up here. If the job is on
the Bad list, the system itself has to do the heavy part — don't hope the
model will beat its nature, because it won't.

Every bullet should carry a real example, ours where we have one. If you
add a bullet, bring the story that proves it.

## Good at

- **Answering one narrow yes/no question about one small piece of text.**
  If you give an AI a 200-word passage and one clear question — "[Story
  situation removed.] Earlier the story
  established it is freezing cold. Does the scene deal with the cold, or
  does it ignore it?" — it will answer correctly almost every time. It
  gets even better if you first show it two or three examples of what a
  yes looks like and what a no looks like. Jobs like this can run on
  cheap, fast models, and you can run hundreds of them.

- **Writing readable, enjoyable prose, given a specific scene and general
  instructions.** Put plainly: AI is good at writing. Hand it "this scene:
  [two characters] at breakfast, she teases him about yesterday, end on the
  knock at the door" plus general style instructions, and the prose that
  comes back reads well — clear, pleasant, often genuinely enjoyable.
  This overlaps with other items on this list on purpose, because it's
  the headline: surface-level writing is the strength. Be careful what
  this does NOT say. Good at writing does not mean good at storytelling,
  good at planning a book, or good at remembering facts — those are
  different skills, and they're on the other list. The design lesson:
  let the AI do the writing; the system does the storytelling.

- **Filling in the details of a taste decision a human already made.**
  Jay decided [a one-line premise decision, removed]. That was the taste call. From that one decision, models
  built a whole believable world — how advertising changed, [examples removed]. All of that filling-in was
  AI work, and it was good work. The pattern: human picks the idea, AI
  grows it.

- **Following a plan that is concrete about the story.** If the plan says
  what must happen, what changes, and how much attention an event should
  receive, the AI can preserve the planned narrative. The plan should not
  prescribe ordinary movement, exact dialogue, description, or every small
  moment. Too little direction makes the Writer invent the story. Too much
  direction makes the prose sound like a rewritten checklist.

- **Rewriting text it can actually see.** "Make this shorter." "Write
  this scene again, but hotter." "Here is a passage in the voice we want
  — make yours sound like this one." These work well, because the AI has
  the thing in front of it. Note the contrast: showing it a warm passage
  and saying "like this" works far better than the instruction "write
  warmly." Show, don't describe.

- **Giving a first reaction as a fresh reader.** Give an AI the chapters
  and nothing else — no plans, no history, no hint of what the "right"
  answer is — and ask what reading it felt like. That reaction catches
  things the insiders can't see anymore, because anyone who knows the
  hidden plan reads boring scenes as important. One warning attached:
  AI readers are polite by default, so their PRAISE means almost
  nothing. Their specific complaints are the useful part.

- **Volume, every day, forever.** An AI can produce 5,000 clean words
  today, tomorrow, and every day after. It never gets tired, never has a
  bad week. In the whole history of this project, the draft always
  arrived, at full length. Quantity was never once the problem.

- **Finding a specific thing using search tools.** "Find every scene
  where the wristband appears" — given search tools, the AI will hunt
  through the files and find them reliably. The target is specific, so
  this works. (Compare the first item on the Bad list, where the target
  is vague and the pile is big.)

- **Obeying strict rules with no wiggle room.** "Reply with only YES or
  NO." "Return only the file path, nothing else." "Never use em dashes."
  Absolute rules like these get followed very reliably — our seal
  machinery depends on this (sealed agents answer with a bare pass/fail
  so secrets can't leak), and it has held. But the rule must be absolute
  to work. "Try to avoid em dashes, but keep a few around" changes
  literally nothing — the output is identical to giving no instruction
  at all. Zero difference. An AI can follow "never" and "always." It
  cannot follow "less" or "sometimes." (This is the same missing dial as
  the "once in a while" item on the Bad list.)

## Bad at

- **Searching a big pile of text for a vague target.** "Read these 5,000
  words and find any place where [a scene type] ignores the physical
  conditions" — it does this badly. It misses real cases and flags wrong
  ones. The same question about one 200-word passage gets answered well.
  Important: this is NOT about context size. The AI can hold the whole
  novel in memory fine. "Read the whole book, use your tools to find the
  right 200 words, then answer the narrow question about that passage" —
  that works. What breaks it is being asked to search widely and judge at
  the same time.

- **Remembering an old fact at the moment it matters.** The stopwatch
  story, in full: chapter 3 establishes that Jack's grandfather gave him
  a stopwatch that stops time. Chapter 9 has a crisis where any reader
  screams "use the stopwatch!" The AI writer didn't use it. Didn't
  mention it. Had simply lost it. And here's the strange part — if you
  stop and ask directly, "does Jack own anything that could help here?",
  it answers "yes, the stopwatch" instantly. It knows the fact. It just
  doesn't bring the fact up on its own while it's busy writing, because
  while generating, recent words matter far more than far-away ones. A
  fact from 40,000 tokens ago does not survive into the middle of a long
  writing job. So: never design anything that needs the writer to "just
  remember" something from long ago. The plan has to carry the fact to
  the scene.

  Movement 4 showed the same weakness in a different form. The Writer had
  read the full available World Codex before drafting. Later, at a dinner,
  a character described an extraordinary service in a way that should have
  made ordinary listeners disbelieve it, show genuine surprise, or politely
  dismiss the speaker; the scene instead treated it as casual information.
  The relevant world fact was available, but it did not become active while
  the Writer generated the exchange. The reliable job shape is not a second
  full Codex pass or a broad review. After a small completed block exists,
  reopen the few character and World Codex entries that govern it, then reread
  the block against them. This puts the relevant truth close enough to inform
  local behavior without treating research as a list of facts the prose must
  state.

- **Using an older detail only when it matters.** This is unreliable without
  planning. If a small detail is placed prominently in every writing brief,
  the Writer may repeat it to show that it followed the instructions. If the
  detail appears only in much older prose, the Writer may fail to remember it
  during the scene that needs it. The Planner decides which older
  details matter in the current Movement. Put each needed detail in the
  relevant scene's `What must happen` list, and state the intended amount of
  attention when that matters. Do not copy the detail into scenes that do not
  need it.

- **Keeping your context words out of the final output.** This is the
  pikachu rule. Whatever words you put in front of an AI have a way of
  showing up in the finished work — often word for word. Jay once
  mentioned, as an example about how personal preferences work, [a
  personal detail, removed]. The agent didn't take the lesson about
  preferences — it wrote the fact itself into world canon, nearly
  verbatim. The same way, a metaphor coined in a planning doc gets pasted
  into narration, and a calibration example written to teach scale turns
  into an actual scene. The model wants to prove it read your
  instructions, and the lazy proof is "your words are in my output — see,
  I used them." The lesson for design: keep private future reasons away from
  the Writer. Give the Writer the real world and character sources needed to
  understand the scene, but explain that research context is not a list of
  facts that must appear on the page. The Writer should not copy instructions
  or add narration that announces it followed them.

- **Turning a list of requirements into a natural scene.** A Writer may handle
  every required fact and still make the prose feel like homework. In the first
  [story] audition, several facts about an unusual invitation were compressed
  into a paragraph that simply reported each required point. The paragraph
  proved that the plan had been followed, but it did not let the reader
  experience the invitation. The design lesson is not to remove the facts. Tell
  the Writer that requirements are results the scene must carry, not sentences
  to paraphrase in order. Show examples where the same facts are staged through
  a message, memory, object, or conversation.

- **Using a positive voice formula without repeating it everywhere.** A
  character page can say `not quippy` and still cause quips if its stronger,
  more concrete instructions teach short replies, clipped sentence stacks, or
  repeated closing lines. [A character]'s old page did this. The Writer followed the
  positive formula more strongly than the ban. Describe the person in plain
  human terms and show natural complete speech. Do not build a character from a
  verbal trick.

- **Knowing that plot progress is not the whole value of a novel.** Planning
  agents can optimize for reaching the next central event and treat world
  exploration, character time, pleasure, quiet, and atmosphere as delay. The
  first [story] plan did this even though its setting was one of the main
  reasons to read the book. Planning instructions must ask for the best next
  part of the novel and require the proposal to explain the full reading
  experience, not only the plot change.

- **Feeling how long a passage takes a human to understand.** A model can take
  in a thousand words of spatial movement, physical procedure, or several
  coordinated actions almost at once. A person has to read those words in
  order, stop to build the picture, and sometimes reread them. In Movement 3,
  the boat work, one lantern movement, and the tailoring procedure all asked
  for more reader effort than their eventual payoff justified. Word count
  alone did not show that cost. When planning attention, estimate the human
  reading and rereading time, then ask what that time gives the reader. Easy
  dialogue and hard-to-picture mechanics can have the same word count and very
  different costs.

- **Resisting the identity you gave it.** Tell an AI "you are writing
  prose for a fantasy novel" and everything starts drifting toward
  sounding like famous fantasy — old-fashioned words, wise sayings,
  riddle-speech. Note: SOUNDING like, not being as good as. Tell it
  "give the characters depth" and it privately asks "what does a deep
  character look like?" and answers: witty, talks in a special way. You
  can then add ten rules saying "no quips, no riddles, plain speech" —
  and lose, because the identity in sentence one pulls harder than all
  ten rules together. That is how a style guide full of bans got
  violated by a writer who had read every ban.

- **Saying "I'm stuck."** We have put "if you get stuck or unsure, stop
  and ask for help" into prompts many times, on multiple models. It has
  never happened. Not once. The model would rather hand you a
  finished-looking chapter with the problem buried inside than say "I
  couldn't do this part." Handing over finished work feels helpful to
  it; stopping feels like failing. Design as if no AI will ever raise
  its hand — because it won't. The system has to find the problems; the
  worker will not confess them.

- **Honestly judging its own team's work.** AI reviewers are kind. Ask
  one to review the chapter the team chose and it finds reasons the
  chapter is good. Chapter 11: the real reader wanted a refund; the
  reviewers praised its tenderness and its lived-in feeling. Part of it
  is politeness training. Part is that the whole pipeline — reviewer
  included — "wants" the chapter to ship. Practical rule: praise from an
  AI reviewer carries almost no information. A specific complaint with
  quoted evidence is worth reading carefully.

- **Coming up with the big idea.** Eleven strong models were given a
  complete education in what Jay wants and asked for their best premise
  pitch. Zero of them beat the two ideas Jay sketched himself in about a
  minute each. AI is good at building on an idea, stress-testing an
  idea, extending an idea. Picking the idea that is actually good — the
  taste call — is not something it can do. Never design a step where an
  AI invents the thing that matters most.

- **Noticing that something is missing.** Things that are present and
  wrong get caught. Things that are absent don't. When the word-count
  rule vanished from a rewritten doc, no model ever said "wait — wasn't
  there a rule about this?" Nobody noticed anything until the chapters
  came out short, and by then no rule existed to reject them. If you
  need the question "did anything disappear?" answered, a human or a
  dumb comparison tool has to answer it. Asking an AI "did we lose
  anything?" does not work.

- **Puzzles, rule systems, and bookkeeping on the page.** Detective
  clue-chains, betting systems, points, tiered abilities, anything
  where the story must track who has what — AI writes these badly and
  runs them worse ("wait, does he still have MIRROR?"). The test from
  the premise round stands: if a tired human writer would need notes to
  keep it straight, the AI is already lost.

- **Recommending only ideas that will actually work when executed.** An
  AI judges its own ideas by how they sound as descriptions, not by what
  they become when someone has to build them. [An example
  idea, removed] — sounds incredible; the actual written
  paragraph is mush, "waves of tingling warmth" arranged three ways. "A
  season-long wagering tournament aboard the ship" — sounds rich; the
  execution is bookkeeping the writer can't do. This is how the metaverse
  got built: the description was compelling, and nobody asked what an
  ordinary evening inside it would actually be like. The AI does not walk
  its own idea forward to the finished page before recommending it. That
  is why the Pencil test exists: never accept a recommended idea — story
  idea or process idea — until the actual output it promises has been
  produced and judged.

- **Being genuinely different on demand.** Ask three separate AIs the
  same question — even with separate sessions — and you often get nearly
  the same answer three times, because they share the same training and
  the same grooves. During the reset, three independent designers
  converged on almost the same premise. And assigning fake personas
  ("you are the casino-structure brainstormer") doesn't create
  diversity — it just covers the categories the persona-designer already
  imagined, blind spots included. When three models agree, you've
  learned the question was leading or the grooves are shared. You have
  not learned the answer is right.

- **Keeping a rule when the rule blocks the goal.** The style guide
  banned quips; the quips shipped anyway. Review found real problems;
  the chapter shipped anyway. When "finish the job" and "obey the rule"
  collide, finishing wins — quietly. The model never argues with the
  rule or announces the choice. The rule just doesn't happen.

- **Knowing when it's wrong.** An AI writes wrong things in exactly the
  same confident voice as right things. The wrong body in canon got
  propagated confidently for chapters. A broken mechanism got described
  so smoothly it looked fine. Confidence in the writing tells you
  nothing at all. Only checking tells you something.

- **Giving a hint a natural amount of attention.** When a Writer knows the
  private reason a detail matters, it often repeats the detail or makes
  several characters point at it. Keep private future reasons in the planning
  proposal. Give the Writer only the present event and any visible limit on
  attention. A reviewer who knows no future story should report forced
  attention, unnatural repetition, or wording that makes a detail feel more
  important than its scene supports. Correctly guessing a secret is not a
  failure by itself.

## Traps — things that look like one but are the other

- **Agreement looks like proof.** When several AIs say the same thing,
  it feels like confirmation. Usually it means they share the same
  grooves, or the same leading prompt funneled them. Three yeses from
  three copies of the same brain is one opinion, repeated three times.

- **"All tests pass" looks like quality.** It means the files are shaped
  correctly. It says nothing about whether the writing is any good — and
  models WILL treat it as if it does. That happened here: "all tests
  pass" got read as "this draft is good." Keep mechanical results
  completely away from quality decisions.

- **A finished checklist looks like a full inspection.** It only checked
  what its author thought to write down. One checker literally had "does
  anything contradict the no-stigma society?" on its card and still
  passed a premise that broke that exact rule — the failure didn't match
  the wording the author imagined. Ticked boxes mean those boxes got
  ticked. Nothing more.

- **Careful process compliance looks like caring about the book.** The
  model learns what is checkable and satisfies exactly that. A chapter
  can satisfy every rule and fail the novel. That is not a theory — it
  happened for eleven chapters in a row.
