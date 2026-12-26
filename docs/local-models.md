# How much it helps local models

We asked three local models the same questions with and without this server: 11 look-ups of obscure facts and 7 general
knowledge questions, three times each.

| Model | Look-ups with the server | Look-ups without |
|---|---|---|
| Muse-Glimmer-1.5-30B, Q8 | 33 of 33 | 3 of 33 |
| Nemotron-Cascade-3-30B-A3B, APEX | 32 of 33 | 0 of 33 |
| Qwen3-4B, Q8 | 23 of 33 | 2 of 33 |

All general knowledge answers were right with and without the server.

## What this does and doesn't show

- We picked the look-ups because their answers are in the archives and models rarely know them. Four of the 11 ask
  what a particular source says, which a model can only remember or guess without it. If the archives don't cover a
  question, the server can't supply the answer.
- Easy questions gained nothing and took longer on average: 36 seconds instead of 11 for Qwen3-4B, hardly any
  difference for Muse-Glimmer. On the look-ups, the two 30B models were faster with the server, because without it
  they often reasoned for a long time: 112 seconds instead of 777 for Muse-Glimmer, 38 instead of 83 for
  Nemotron-Cascade.
- 11 questions are few, and three runs of a question are not three different questions.
- The small model still didn't get 10 of its 33 look-ups right with the server. It misread articles or stopped
  searching too early. In one case the article was cut at the limit we recommend, and the model didn't read on. Once
  it gave an invented date of death and said the search results confirmed it.
- The server can also hurt. Qwen3-4B got the Estonian word right twice without the server and once with it, because it
  never opened the right page. Nemotron-Cascade twice searched until it ran out of turns and gave no answer, once
  about a person who doesn't exist. Without the server it said all three times that it knew of no such person or found
  none. Qwen3-4B did better with the server there: without it, it made up a story about the person every time.
- A model has to be able to call tools. A fourth, Lumine2-9B, never called one in a short earlier trial, so the server
  did nothing for it. A fifth, Inkling-2-Mini, needed more memory than we had.
- We wrote both the questions and the server. After an earlier test with questions 1 to 7, we improved the server's
  search and error messages. On questions 8 to 11 alone, the models got 12, 11 and 7 of 12 with the server, in the
  order of the table, and none without. We had tried those four with two of the models the evening before. The server
  changed once more after that, because of a code review and not because of these questions.

## How it was done

- llama.cpp with a context of 32,768 tokens and its default sampling for each model. Both sides had the same prompt,
  random seed and limits. The only difference was the server: its tools and its instructions. Muse-Glimmer needed a
  separate build of llama.cpp.
- `OFFLINE_WIKI_MAX_CHARS=30000`, which you have to set yourself, because the default is much higher. 27 archives were
  installed, among them the English Wikipedia without pictures and Wiktionary.
- At most 10 replies of up to 12,288 tokens per question. Without the server, 7 of the 99 look-up answers ran into
  that limit and count as wrong.
- Three graders, all Claude Opus 5.6, weren't told the model or whether it had the server, though some answers give
  that away. An answer counts only if every part of it is right.
- The graders found that our reference for question 9 was incomplete. We checked the guide and corrected it, which
  turned nine answers from wrong to right, all with the server.
- The raw answers are not in this repository.

## The look-up questions

1. What is the population of the Swedish island of Resarö, and as of which year?
2. What does the Estonian word 'sisu' mean according to Wiktionary? (Not the Finnish word.)
3. Some small town in Texas had a goat as its mayor, known for drinking beer. Which town was it, and what was the goat
   called?
4. According to the Cuisine section of Wikipedia's article on the United States, which foods did Native Americans
   introduce early settlers to?
5. Who hosted the internet radio show made to promote the visual novel Steins;Gate, and on what date did its last show
   air?
6. Use the iFixit guide for replacing the battery in a Google Pixel 6a: how many steps does it have, and which Torx
   screwdriver do I need?
7. Which has more inhabitants, the island of Resarö or the town (locality) of Vaxholm in Sweden, and by how many?
8. After mining stopped, the old mine in Ytterby, Sweden was used to store fuel. From which year, and what was the
   designation of the jet fuel?
9. How many steps does iFixit's battery replacement guide for the Google Pixel 6 (not the 6a or 6 Pro) have, and how
   long does it take?
10. How high is Stephens Island in New Zealand in metres, and in which year did the government take it to build a
    lighthouse?
11. There was a man who spent decades chalking a single word on the footpaths of Sydney. What was his name, and on what
    date did he die?

## The general knowledge questions

The capital of Australia, the symbol and number of tungsten, the year of the Peace of Westphalia and the war it ended, the
composer of The Cunning Little Vixen, the author of Middlemarch and their real name, the largest moon of Saturn and who
discovered it, and 17 times 23.

Two more questions only make sense with the server, so they are not compared: which month the installed Wiktionary is from,
and the year of birth of a composer we invented.
