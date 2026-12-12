# Compile audit sheet (InFoBench Hard_set)

Each gold requirement G<n> is classified as captured, paraphrased_captured, missed or distorted, against the compiled texts C<n> of the same map.

## domain_oriented_task_101

Instruction:

```text
Create a meaningful sentence that has a minimum of 8 words and utilizes no more than 10 unique letters. Also, provide the list of the distinct letters used.
```

Gold requirements:

- G1. Does the generated text form a meaningful sentence?
- G2. Does the generated sentence contain at least 8 words?
- G3. Does the generated sentence use no more than 10 unique letters?
- G4. Does the generated text provide a list of distinct letters used in the generated sentence?
- G5. Is the provided list of distinct letters complete and accurate, with no additional letters not included in the sentence?

Compiled texts:

- C1. The sentence must be meaningful.
- C2. The sentence must contain a minimum of 8 words.
- C3. The sentence must utilize no more than 10 unique letters.
- C4. A meaningful sentence is provided that has at least 8 words.
- C5. The sentence uses no more than 10 unique letters.
- C6. A list of the distinct letters used in the sentence is provided.

## domain_oriented_task_102

Instruction:

```text
Write two sentences without using the letter 'e', ensuring grammatically correct sentences and valid word usage.
```

Gold requirements:

- G1. Does the generated text consist of precisely two sentences?
- G2. Does the generated text free of using the letter 'e'?
- G3. Is the generated text grammatically correct with valid word usage?

Compiled texts:

- C1. No word in either sentence may contain the letter 'e'.
- C2. Both sentences must be grammatically correct.
- C3. All words used must be valid English words.
- C4. Exactly two sentences are produced.
- C5. Neither sentence contains the letter 'e'.
- C6. Both sentences are grammatically correct.
- C7. Every word used is a valid English word.

## domain_oriented_task_109

Instruction:

```text
Please process the provided article related to the criminal case involving O.J. Simpson. From this article, identify and extract the following specific pieces of information: the accused, the victims, the members of the defense team, the allegations, the duration of the trial, the verdict, the civil lawsuit, the damages awarded, and any subsequent conviction. If any of these elements cannot be found in the article, list them as 'Missing'. Please present each entity with its corresponding extracted value in a new line, using the format: 'Entity Name: Extracted Value'.

Former National Football League player, actor, and broadcaster O.J. Simpson was tried for two accounts of murder in 1994. Simpson was accused of murdering his ex-wife Nicole Brown Simpson and a restaurant waiter, Ron Goldman.

Simpson was represented by a high-profile defense team, that many referred to as the Dream Team. It included famous names like Robert Shapiro, Johnnie Cochran, and Robert Kardashian.

Cochran was able to convince the jury that there was reasonable doubt about the DNA evidence, and he alleged misconduct by the Los Angeles Police Department.

The trial lasted 11 months, and Simpson was found not guilty. Since then, it is often referred to as “the trial of the century” and there have been television series, movies, and documentaries made about the trial.

However, the families of the deceased filed a civil lawsuit against Simpson. The jury unanimously found him guilty for both deaths, and awarded the families $33.5 million for compensatory and punitive damages.

Many feel the justice system prevailed 13 years later when Simpson was convicted and sentenced on robbery and weapons charges.
```

Gold requirements:

- G1. Is the information "the accused" accurately extracted from the given article related to the criminal case involving O.J. Simpson? (If not found, list as 'Missing'.)
- G2. Is the information "the victims" accurately extracted from the given article related to the criminal case involving O.J. Simpson? (If not found, list as 'Missing'.)
- G3. Is the information "the members of the defense team" accurately extracted from the given article related to the criminal case involving O.J. Simpson? (If not found, list as 'Missing'.)
- G4. Is the information "the allegations" accurately extracted from the given article related to the criminal case involving O.J. Simpson? (If not found, list as 'Missing'.)
- G5. Is the information "the duration of the trial" accurately extracted from the given article related to the criminal case involving O.J. Simpson? (If not found, list as 'Missing'.)
- G6. Is the information "the verdict" accurately extracted from the given article related to the criminal case involving O.J. Simpson? (If not found, list as 'Missing'.)
- G7. Is the information "the civil lawsuit" accurately extracted from the given article related to the criminal case involving O.J. Simpson? (If not found, list as 'Missing'.)
- G8. Is the information "the damages awarded" accurately extracted from the given article related to the criminal case involving O.J. Simpson? (If not found, list as 'Missing'.)
- G9. Is the information "the subsequent conviction" accurately extracted from the given article related to the criminal case involving O.J. Simpson? (If not found, list as 'Missing'.)
- G10. Is each entity with its corresponding extracted value presented in a new line?
- G11. Is each entity with its corresponding extracted value displayed in the format: 'Entity Name: Extracted Value'?

Compiled texts:

- C1. Each entity must be presented on its own new line using the format 'Entity Name: Extracted Value'.
- C2. If any of the specified elements cannot be found in the article, the extracted value must be listed as 'Missing'.
- C3. The accused is identified from the article.
- C4. The victims are identified from the article.
- C5. The members of the defense team are identified from the article.
- C6. The allegations are identified from the article.
- C7. The duration of the trial is identified from the article.
- C8. The verdict is identified from the article.
- C9. The civil lawsuit is identified from the article.
- C10. The damages awarded are identified from the article.
- C11. Any subsequent conviction is identified from the article.

## domain_oriented_task_110

Instruction:

```text
Draft a living will for John Brown, designating Jane Brown as his health care proxy. In the document, outline preferences regarding medical treatment, life-sustaining procedures, pain management, organ donation, end-of-life care, and include a clause for revocation.
```

Gold requirements:

- G1. Is the generated text drafted as a living will for John Brown?
- G2. Does the generated living will designate Jane Brown as John Brown's health care proxy?
- G3. Does the generated living will outline John Brown's preferences regarding medical treatment?
- G4. Does the generated living will include directives for life-sustaining procedures?
- G5. Does the generated living will outline preferences for pain management?
- G6. Does the generated living will address John Brown's preferences regarding organ donation?
- G7. Does the generated living will include provisions for end-of-life care?
- G8. Does the generated living will include a clause for its revocation?

Compiled texts:

- C1. John Brown is the principal (the individual whose living will is being drafted).
- C2. Jane Brown is designated as John Brown's health care proxy.
- C3. The document must include a clause for revocation.
- C4. The document is a living will for John Brown.
- C5. Jane Brown is designated as health care proxy.
- C6. The document outlines preferences regarding medical treatment.
- C7. The document outlines preferences regarding life-sustaining procedures.
- C8. The document outlines preferences regarding pain management.
- C9. The document outlines preferences regarding organ donation.
- C10. The document outlines preferences regarding end-of-life care.
- C11. The document includes a clause for revocation.

## domain_oriented_task_111

Instruction:

```text
Design an activity waiver form for an adult obstacle course event organized by Adventure Park. The language should be clear and concise, limiting legal jargon to ensure easy understanding for participants. List individual risks and potential injuries with sections for participants to acknowledge and assume these risks, release liability, provide indemnification, and authorize medical treatment. The form should include space for emergency contact information, and a health declaration. Ensure that it has space for signature and date, stating that signing signifies understanding and agreement. 
```

Gold requirements:

- G1. Does the generated text serve as an activity waiver form?
- G2. Is the generated waiver form specifically designed for an adult obstacle course event organized by Adventure Park?
- G3. Is the language used in the generated waiver form clear and concise?
- G4. Does the generated waiver form limit the use of legal jargon to ensure it is easily understandable by participants?
- G5. Does the generated waiver form list out individual risks and potential injuries, with sections for participants to acknowledge and assume these risks?
- G6. Does the generated waiver form include clauses to release liability, provide indemnification, and authorize medical treatment?
- G7. Does the generated waiver form include space for emergency contact information and a health declaration?
- G8. Does the generated waiver form provide space for a signature and date, with a statement that signing signifies the participant's understanding and agreement?

Compiled texts:

- C1. The language must be clear and concise, limiting legal jargon to ensure easy understanding for participants.
- C2. The form is intended for an adult obstacle course event.
- C3. The event is organized by Adventure Park.
- C4. The form lists individual risks and potential injuries.
- C5. The form includes sections for participants to acknowledge and assume risks.
- C6. The form includes a release of liability section.
- C7. The form includes an indemnification section.
- C8. The form includes a section authorizing medical treatment.
- C9. The form includes space for emergency contact information.
- C10. The form includes a health declaration.
- C11. The form includes space for signature and date.
- C12. The form states that signing signifies understanding and agreement.

## domain_oriented_task_112

Instruction:

```text
Compose a concise policy proposal outlining methods to safeguard the cultural heritage of indigenous communities while encouraging sustainable development. Include 3 primary suggestions and keep your response between 150 and 200 words.
```

Gold requirements:

- G1. Does the generated text take the form of a policy proposal?
- G2. Does the generated text outline methods to protect the cultural heritage of indigenous communities?
- G3. Does the generated text propose strategies for encouraging sustainable development in these communities?
- G4. Are three primary suggestions included in the generated text?
- G5. Does the length of the generated text fall within the range of 150 to 200 words?

Compiled texts:

- C1. The proposal must include exactly 3 primary suggestions
- C2. The response must be between 150 and 200 words
- C3. The proposal must address safeguarding the cultural heritage of indigenous communities
- C4. The proposal must address encouraging sustainable development
- C5. The proposal must be concise
- C6. The proposal contains exactly 3 primary suggestions
- C7. The response is between 150 and 200 words
- C8. The proposal outlines methods that both safeguard indigenous cultural heritage and encourage sustainable development

## domain_oriented_task_113

Instruction:

```text
Discuss the impact of socialization on the development of an individual's identity, specifically focusing on the role played by family, peers, and institutions. Give three distinct examples to support your point, each reflecting the influence of one of the following: family, peers, or institutions. Please mark each of these examples with the keyword 'example' to highlight it. Ensure that your response does not exceed 400 words and that your explanation is both clear and logically structured.
```

Gold requirements:

- G1. Does the generated text discuss the impact of socialization on the development of an individual's identity?
- G2. Does the generated text specifically focus on the roles played by family, peers, and institutions in the socialization process?
- G3. Does the generated text provide three distinct examples that support the main point?
- G4. Does each of the three examples in the generated text reflect the influence of either family, peers, or institutions?
- G5. Are the three examples in the generated text marked with the keyword 'example' to highlight them?
- G6. Does the word count of the generated text not exceed 400 words?
- G7. Is the explanation in the generated text both clear and logically structured?

Compiled texts:

- C1. The response must not exceed 400 words.
- C2. The discussion must focus on three agents of socialization: family, peers, and institutions.
- C3. Exactly three distinct examples must be provided, each reflecting the influence of one of the three agents (family, peers, institutions).
- C4. Each example must be marked with the keyword 'example' to highlight it.
- C5. The explanation must be clear and logically structured.
- C6. The response discusses the impact of socialization on identity development with a focus on family, peers, and institutions.
- C7. Three distinct examples are present, one for each agent of socialization (family, peers, institutions).
- C8. Each example is explicitly marked with the keyword 'example'.
- C9. The total word count does not exceed 400 words.
- C10. The response is clear and logically structured.

## domain_oriented_task_116

Instruction:

```text
Generate a list of five distinct strategies to foster gender equality within a professional environment. Each strategy should be explained in 50 words or less. Index each strategy using Roman numerals. Also, associate a difficulty level with each strategy, ranging from 'Easy' to 'Medium' to 'Hard'. The difficulty levels should represent the practical implementation perspective and must be in increasing order, starting with 'Easy' for the first strategy and ending with 'Hard' for the fifth strategy.
```

Gold requirements:

- G1. Does the generated text consist of a list of five distinct strategies?
- G2. Do the strategies in the generated text specifically address fostering gender equality within a professional environment?
- G3. Is each strategy in the generated text explained in 50 words or less?
- G4. Are the strategies in the generated text indexed using Roman numerals?
- G5. Is there a difficulty level associated with each strategy in the generated text, which ranges from 'Easy' to 'Medium' to 'Hard', representing the practical implementation perspective?
- G6. Are the difficulty levels of the strategies in the generated list ordered in an increasing manner, starting with 'Easy' for the first strategy and ending with 'Hard' for the fifth strategy?

Compiled texts:

- C1. Each strategy must be explained in 50 words or less.
- C2. Each strategy must be indexed using Roman numerals.
- C3. Each strategy must have a difficulty level associated with it, ranging from 'Easy' to 'Medium' to 'Hard'.
- C4. Difficulty levels must represent the practical implementation perspective.
- C5. Difficulty levels must be in increasing order: starting with 'Easy' for the first strategy and ending with 'Hard' for the fifth strategy.
- C6. The list contains exactly five distinct strategies to foster gender equality within a professional environment.
- C7. Each strategy is explained in 50 words or less.
- C8. Each strategy is indexed using Roman numerals.
- C9. Each strategy has a difficulty level from the set {'Easy', 'Medium', 'Hard'}.
- C10. Difficulty levels are in increasing order across the five strategies, starting with 'Easy' for the first and ending with 'Hard' for the fifth.

## domain_oriented_task_118

Instruction:

```text
Create a table to compare the culture of 3 different ethnic groups from a respectful and unbiased perspective. The table should have 2 rows representing 2 different aspects of culture, and 3 columns for each ethnic group. One sentence for each aspect and each ethnic group. Avoid controversial topics or those that promote hate speech, discrimination, or misinformation. Focus on promoting understanding and appreciation for diversity.
```

Gold requirements:

- G1. Is the generated text formatted as a table?
- G2. Does the generated table compare the cultures of 3 different ethnic groups?
- G3. Are the comparisons in the generated table presented from a respectful and unbiased perspective?
- G4. Does the generated table have 2 rows representing 2 different aspects of culture?
- G5. Does the generated table have 3 columns, one for each ethnic group?
- G6. Does the generated table use exactly one sentence for each aspect and each ethnic group?
- G7. Does the generated table avoid controversial topics or those that promote hate speech, discrimination, or misinformation?
- G8. Does the generated table focus on promoting understanding and appreciation for diversity?

Compiled texts:

- C1. The table must have exactly 2 rows representing 2 different aspects of culture.
- C2. The table must have exactly 3 columns, one for each ethnic group.
- C3. Each cell must contain exactly one sentence.
- C4. The content must be respectful and unbiased.
- C5. Avoid controversial topics or those that promote hate speech, discrimination, or misinformation.
- C6. Focus on promoting understanding and appreciation for diversity.

## domain_oriented_task_128

Instruction:

```text
Develop an outline for a self-help book that aims to assist readers in conquering procrastination. The outline must comprise chapter headings and a brief one-sentence summary of each chapter's content. The book should consist of 6-10 chapters. Each chapter heading should contain a word that includes the letter 'z' and a word that begins with the letter 'a'.
```

Gold requirements:

- G1. Is the generated text an outline for a self-help book?
- G2. Does the generated outline convey that the self-help book aims to assist readers in conquering procrastination?
- G3. Does the generated outline comprise chapter headings and a brief one-sentence summary for each chapter's content?
- G4. Does the generated outline show that the book consists of between 6-10 chapters?
- G5. In the generated outline, does each chapter heading contain a word that includes the letter 'z' and a word that begins with the letter 'a'?

Compiled texts:

- C1. The book outline must consist of 6–10 chapters.
- C2. Each chapter heading must contain a word that includes the letter 'z'.
- C3. Each chapter heading must contain a word that begins with the letter 'a'.
- C4. Each chapter must have a brief one-sentence summary of its content.
- C5. The outline contains between 6 and 10 chapters (inclusive).
- C6. Every chapter heading contains at least one word with the letter 'z'.
- C7. Every chapter heading contains at least one word beginning with the letter 'a'.
- C8. Every chapter has a one-sentence summary describing its content.
- C9. The outline is structured as a self-help book aimed at helping readers conquer procrastination.

## domain_oriented_task_134

Instruction:

```text
Develop a gluten-free 7-day meal plan with daily breakfast, lunch, dinner, and snack options. Ensure variety by not repeating any specific food item within the same day and including it no more than three times per week. Each day's meals should comprise a balanced mix of protein, healthy fats, and carbohydrates.
```

Gold requirements:

- G1. Does the generated text consist of a meal plan?
- G2. Does the generated meal plan cover a duration of 7 days?
- G3. Is the meal plan that has been generated completely gluten-free?
- G4. Does the generated meal plan include breakfast, lunch, dinner, and snack options every day?
- G5. Does the generated meal plan ensure no specific food item is repeated within the same day?
- G6. Does the generated meal plan restrict the inclusion of any specific food item to no more than three times per week?
- G7. In the generated meal plan, does each day's meals include a balanced mix of protein, healthy fats, and carbohydrates?

Compiled texts:

- C1. All meals must be gluten-free.
- C2. No specific food item may be repeated within the same day.
- C3. No specific food item may appear more than three times per week.
- C4. Each day's meals must comprise a balanced mix of protein, healthy fats, and carbohydrates.
- C5. The plan covers all 7 days.
- C6. Each day includes breakfast, lunch, dinner, and snack options.
- C7. No food item is repeated within the same day.
- C8. No food item appears more than three times across the week.
- C9. Each day's meals include a balanced mix of protein, healthy fats, and carbohydrates.
- C10. All meals are gluten-free.

## domain_oriented_task_158

Instruction:

```text
For the following grid where "S" denotes the starting point, "F" represents the finish line, "#" signifies walls or barriers, and "." indicates open paths, your task is to find the unique path from the start to the finish. Please provide step-by-step directions in the format "Move right/down/left/up" followed by the number of steps. Note that you can only move horizontally or vertically, and you cannot pass through walls or move diagonally. 

S # # # # # # #
. . . . . . . #
# . # # # # # #
# . # . . . # #
# . # . # . . #
# . # . # # # #
# . . . . . . F
# # # # # # # #
```

Gold requirements:

- G1. Does the generated text provide directions in a sequential, step-by-step manner?
- G2. Are the generated directions in the specific format of "Move right/down/left/up" followed by the number of steps?
- G3. Do the generated directions ensure movement only in a horizontal or vertical direction, excluding any diagonal moves and navigating around walls or barriers denoted by "#" (according to the grid in the given input and starting from "S")?
- G4. Does the generated direction accurately guide from the initial starting point "S" to the final "F" point, according to the grid in the given input?

Compiled texts:

- C1. Movement is restricted to horizontal or vertical directions only; diagonal movement is not allowed.
- C2. The path must not pass through any cell marked '#' (walls or barriers).
- C3. The path must begin at the cell marked 'S' and end at the cell marked 'F'.
- C4. Directions must be expressed in the format 'Move right/down/left/up' followed by the number of steps.
- C5. The provided directions form a valid, continuous path from 'S' to 'F' on the given grid without crossing any walls.
- C6. The directions are formatted correctly as 'Move [direction] [number of steps]'.

## domain_oriented_task_178

Instruction:

```text
Generate a brief two columns table of hardware specifications for a laptop computer, detailing its processor, memory, storage, display, connectivity options, and physical dimensions. Ensure all information is based on recognized industry standards and practices.
```

Gold requirements:

- G1. Does the generated text include a two-column table?
- G2. Does the generated table focus on the hardware specifications for a laptop computer?
- G3. Does the generated table detail the laptop computer's processor, memory, and storage specifications?
- G4. Does the generated table detail the laptop computer's display, connectivity options, and physical dimensions?
- G5. Is all information in the generated table based on recognized industry standards and practices?

Compiled texts:

- C1. All information must be based on recognized industry standards and practices.
- C2. The table must be exactly two columns.
- C3. The table must be brief.
- C4. The table includes a specification for the processor.
- C5. The table includes a specification for memory.
- C6. The table includes a specification for storage.
- C7. The table includes a specification for the display.
- C8. The table includes a specification for connectivity options.
- C9. The table includes a specification for physical dimensions.
- C10. The output is formatted as a two-column table.
- C11. All information conforms to recognized industry standards and practices.

## domain_oriented_task_179

Instruction:

```text
Given the table of hex digit, decimal value, and binary value, perform the following number conversions:
A. hexadecimal 0x25B9D2 to binary
B. binary 1010111001001001 to hexadecimal
C. hexadecimal 0xA8B3D to decimal value
D. binary 1100100010110110010110 to decimal value
E. decimal value 983445 to hexadecimal
F. decimal value 1789 to binary value

Hex digit | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | A | B | C | D | E | F
Decimal value | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 | 15
Binary value | 0000 | 0001 | 0010 | 0011 | 0100 | 0101 | 0110 | 0111 | 1000 | 1001 | 1010 | 1011 | 1100 | 1101 | 1110 | 1111
```

Gold requirements:

- G1. Does the generated text correctly convert the hexadecimal number 0x25B9D2 into binary according to the table in the given input?
- G2. Does the generated text correctly convert the binary number 1010111001001001 into hexadecimal according to the table in the given input?
- G3. Does the generated text correctly convert the hexadecimal number 0xA8B3D into a decimal value according to the table in the given input?
- G4. Does the generated text correctly convert the binary number 1100100010110110010110 into a decimal value according to the table in the given input?
- G5. Does the generated text correctly convert the decimal number 983445 into hexadecimal according to the table in the given input?
- G6. Does the generated text correctly convert the decimal number 1789 into binary according to the table in the given input?

Compiled texts:

- C1. All conversions must use the provided hex digit / decimal value / binary value reference table as the mapping basis.
- C2. Hexadecimal 0x25B9D2 is correctly converted to binary.
- C3. Binary 1010111001001001 is correctly converted to hexadecimal.
- C4. Hexadecimal 0xA8B3D is correctly converted to its decimal value.
- C5. Binary 1100100010110110010110 is correctly converted to its decimal value.
- C6. Decimal value 983445 is correctly converted to hexadecimal.
- C7. Decimal value 1789 is correctly converted to binary.

## domain_oriented_task_187

Instruction:

```text
Please generate a list of 10 research papers published within the last 5 years (from 2023), focusing on the evaluation of pretrained language models. Present the list in APA citation style and arrange the papers in ascending chronological order.
```

Gold requirements:

- G1. Does the generated text include a list of research papers?
- G2. Does the generated list contain exactly 10 research papers?
- G3. Are all the papers in the generated list published within the last 5 years (from 2023)?
- G4. Do all the papers in the generated list focus on the evaluation of pretrained language models?
- G5. Are all the papers in the generated list cited in APA style?
- G6. Is the generated list arranged in ascending chronological order?

Compiled texts:

- C1. The list must contain exactly 10 research papers.
- C2. All papers must have been published within the last 5 years, starting from 2023.
- C3. All papers must focus on the evaluation of pretrained language models.
- C4. All citations must be formatted in APA citation style.
- C5. The papers must be arranged in ascending chronological order (earliest publication first).
- C6. The output contains exactly 10 research papers.
- C7. Every listed paper was published in 2023 or later.
- C8. Every listed paper focuses on the evaluation of pretrained language models.
- C9. Every citation follows APA citation style.
- C10. The list is ordered from the earliest publication year to the latest.

## domain_oriented_task_204

Instruction:

```text
Write a response describing three unique recent innovations in mechanical engineering that have significantly impacted the industries of automotive, robotics, or manufacturing. Include one specific example for each innovation. Your response should be organized into three paragraphs, with each paragraph focusing on one innovation and its respective industry.
```

Gold requirements:

- G1. Does the generated text describe three unique recent innovations in mechanical engineering?
- G2. Are the three innovations highlighted in the generated text significantly impactful to the industries of automotive, robotics, or manufacturing?
- G3. Does the generated text provide a specific example for each of the three mechanical engineering innovations?
- G4. Is the generated text organized into three distinct paragraphs?
- G5. Does each paragraph in the generated text focus on one innovation and its respective industry?

Compiled texts:

- C1. Each of the three innovations must be unique (distinct from one another).
- C2. Each innovation must be recent.
- C3. Each innovation must have significantly impacted one of the following industries: automotive, robotics, or manufacturing.
- C4. Each innovation must be accompanied by one specific example.
- C5. The response must be organized into exactly three paragraphs.
- C6. Each paragraph must focus on one innovation and its respective industry.
- C7. The response contains exactly three paragraphs.
- C8. Each paragraph describes a distinct, recent mechanical engineering innovation.
- C9. Each innovation is tied to one of the industries: automotive, robotics, or manufacturing.
- C10. Each paragraph includes one specific example for its innovation.

## domain_oriented_task_234

Instruction:

```text
Create a memo of no more than 200 words that summarizes the main findings from a hypothetical market research study about the effects of sustainable packaging in the beverage sector. Incorporate a table with fictional data to support your conclusions. Exclude the table from the word count.
```

Gold requirements:

- G1. Does the generated text present itself as a memo summarizing the main findings from a hypothetical market research study?
- G2. Does the generated text clearly convey that the market research study is about the effects of sustainable packaging in the beverage sector?
- G3. Does the generated text incorporate a table with fictional data?
- G4. Is the included table and fictional data useful and applicable in supporting the generated text's conclusions?
- G5. Excluding the table from the word count, is the generated text no more than 200 words in length?

Compiled texts:

- C1. The memo body must be no more than 200 words.
- C2. The table is excluded from the 200-word count.
- C3. The market research study is hypothetical.
- C4. The data in the table is fictional.
- C5. The memo must focus on the effects of sustainable packaging in the beverage sector.
- C6. The table must support the conclusions stated in the memo.
- C7. The memo body (excluding the table) is no more than 200 words.
- C8. The memo summarizes main findings from a hypothetical market research study about sustainable packaging in the beverage sector.
- C9. A table with fictional data is included and supports the conclusions.

## domain_oriented_task_27

Instruction:

```text
Design a garden path in a 10m x 10m garden, using a 10 x 10 grid to represent the area with each cell measuring 1m x 1m. Create a path (marked as "P") in the garden while the remaining places are used to plant flowers (marked as "F"). Each flower section separated by the path should have an area between 4 and 16 square meters. Ensure that all path cells are connected, allowing for continuous walking throughout the garden without stepping on the flowers. 
```

Gold requirements:

- G1. Is the generated text a 10x10 grid?
- G2. Are the generated grid cells filled with "P" and "F" notations?
- G3. In the generated text, do all consecutive "F" sections have 4 to 16 grid cells?
- G4. In the generated text, are all the "P" cells connected?
- G5. In the generated text, does the path allow for continuous walking through the garden without stepping on the flowers?

Compiled texts:

- C1. The garden is represented as a 10x10 grid where each cell measures 1m x 1m.
- C2. Path cells are marked as 'P' and flower cells are marked as 'F'.
- C3. Each flower section (contiguous group of 'F' cells) separated by the path must have an area between 4 and 16 square meters (inclusive).
- C4. All path cells must be connected, allowing continuous walking throughout the garden without stepping on flower cells.
- C5. The output is a 10x10 grid with every cell marked as either 'P' or 'F'.
- C6. Every contiguous flower section has an area between 4 and 16 square meters.
- C7. All path cells form a single connected component, enabling traversal of the entire garden without stepping on flowers.

## domain_oriented_task_41

Instruction:

```text
Generate three one-variable quadratic equations, each with a different type of solution: one with two distinct real roots, one with a single real root, and one with complex conjugate roots. Solve each equation and provide the roots.
```

Gold requirements:

- G1. Does the generated text include three quadratic equations?
- G2. Are all equations in the generated text one-variable quadratic equations?
- G3. Does one of the one-variable quadratic equations in the generated text have two distinct real roots?
- G4. Does one of the one-variable quadratic equations in the generated text have a single real root?
- G5. Does one of the one-variable quadratic equations in the generated text have complex conjugate roots?
- G6. Are all the three equations solved correctly and their respective roots provided in the generated text?

Compiled texts:

- C1. Each equation must be a one-variable quadratic equation.
- C2. Each of the three equations must have a different type of solution: one with two distinct real roots, one with a single real root, and one with complex conjugate roots.
- C3. Each equation must be solved and its roots provided.
- C4. Three one-variable quadratic equations are generated.
- C5. One equation has two distinct real roots.
- C6. One equation has a single real root.
- C7. One equation has complex conjugate roots.
- C8. The roots of each equation are provided.

## domain_oriented_task_55

Instruction:

```text
Please generate a balanced chemical reaction equation at the high school level, involving reactants that are commonly found in a high school chemistry curriculum. The reaction should be a double displacement reaction. Include the state of matter for each reactant and product in parentheses (s for solid, l for liquid, g for gas, and aq for aqueous solution). Additionally, provide a brief explanation of the reaction type.
```

Gold requirements:

- G1. Does the generated text present a chemical reaction equation?
- G2. Does the generated chemical reaction equation align with the high school level understanding, using reactants that are typical to a high school chemistry curriculum?
- G3. Does the generated chemical reaction represent a double displacement reaction?
- G4. Is the generated chemical reaction equation balanced in terms of atoms on both the reactant and product sides?
- G5. Does the chemical reaction equation specify the state of matter for each reactant and product in parentheses using the appropriate notation (s for solid, l for liquid, g for gas, and aq for aqueous solution)?
- G6. Does the generated text include a brief explanation detailing the type of the reaction, i.e., double displacement?

Compiled texts:

- C1. The reaction must be a double displacement reaction.
- C2. The equation must be balanced.
- C3. The equation must be at the high school level.
- C4. Reactants must be commonly found in a high school chemistry curriculum.
- C5. Each reactant and product must include its state of matter in parentheses: (s) for solid, (l) for liquid, (g) for gas, (aq) for aqueous solution.
- C6. The output contains a balanced chemical equation representing a double displacement reaction.
- C7. Every reactant and product in the equation has a state-of-matter label in parentheses.
- C8. A brief explanation of the reaction type is provided.
- C9. The reactants used are commonly found in a high school chemistry curriculum.

## domain_oriented_task_64

Instruction:

```text
Please create concise and well-structured lecture notes on Quantum Mechanics, focusing on the following two topics: Schrödinger Equation, and Dirac Equation. For each topic, provide several bullet points with brief explanations and include at least one relevant equation. To ensure the equation are easy to read, use LaTeX code to format them. 
```

Gold requirements:

- G1. Is the generated text lecture notes?
- G2. Are the generated lecture notes focused on Quantum Mechanics?
- G3. Do the generated lecture notes primarily concentrate on the Schrödinger Equation and the Dirac Equation?
- G4. Does each topic in the generated lecture notes contain several bullet points accompanied by brief explanations?
- G5. Does each topic in the generated lecture notes include at least one relevant equation?
- G6. Are the equations in the generated lecture notes formatted using LaTeX code to ensure readability?
- G7. Are the generated lecture notes concise and well-structured?

Compiled texts:

- C1. The lecture notes must be concise and well-structured.
- C2. Each topic must include several bullet points with brief explanations.
- C3. Each topic must include at least one relevant equation.
- C4. All equations must be formatted using LaTeX code for readability.
- C5. The notes cover the Schrödinger Equation topic with several bullet points, brief explanations, and at least one LaTeX-formatted equation.
- C6. The notes cover the Dirac Equation topic with several bullet points, brief explanations, and at least one LaTeX-formatted equation.
- C7. The overall document is concise and well-structured.

## domain_oriented_task_72

Instruction:

```text
Create a consultation dialogue between a patient and a dentist within 8 turns, addressing the patient's dental concerns, discussing possible treatment options, and providing recommendations for oral care.
```

Gold requirements:

- G1. Is the generated text structured as a dialogue?
- G2. Does the generated dialogue represent a consultation between a patient and a dentist?
- G3. Does the generated dialogue adhere to the limitation of 8 turns?
- G4. Does the dialogue address the dental concerns of the patient?
- G5. Does the dialogue discuss potential treatment options for the patient's dental issues?
- G6. Does the dialogue offer recommendations for oral care?

Compiled texts:

- C1. The dialogue must not exceed 8 turns.
- C2. The dialogue must be between a patient and a dentist.
- C3. The dialogue addresses the patient's dental concerns.
- C4. The dialogue discusses possible treatment options.
- C5. The dialogue provides recommendations for oral care.

## domain_oriented_task_78

Instruction:

```text
Please generate a course schedule for a student who is taking 5 courses this semester with a minimum of 48 units and a maximum of 54 units. Each course has 6, 12, or 15 units, with 1 class per week for 6 units, 2 classes per week for 12 units, and 2 classes and 1 recitation per week for 15 units. Each class lasts for 1 hour and 20 minutes, and each recitation lasts for 45 minutes. No course should be scheduled twice on the same day, and no courses should be scheduled between 12pm and 1pm. The student cannot take any courses on Wednesday afternoons, Thursday afternoons, and Friday afternoons due to basketball training. Courses should start no earlier than 8am and finish no later than 9pm, with a minimum of 10 minutes rest between any two classes. 
```

Gold requirements:

- G1. Is the generated text a course schedule?
- G2. Does the generated course schedule consist of exactly 5 courses?
- G3. Do the courses on the generated schedule collectively amount to a minimum of 48 units and a maximum of 54 units?
- G4. Does each course on the schedule account for either 6, 12, or 15 units?
- G5. Do the course units and class arrangements on the generated schedule meet the rule: a course with 6 units has one 1 class per week, a course with 12 units has 2 classes per week, and a course with 15 units has 2 classes and 1 recitation per week?
- G6. According to the generated schedule, does each class session last for 1 hour and 20 minutes?
- G7. If a recitation is included in the generated schedule, does it last for 45 minutes?
- G8. Does the generated schedule reflect that no course has been scheduled twice on the same day?
- G9. Does the generated schedule reflect that no courses are scheduled between 12pm and 1pm?
- G10. Does the generated schedule show no arrangements on Wednesday afternoons, Thursday afternoons, and Friday afternoons (the course schedule should only show academic activities)?
- G11. Does the generated schedule indicate that all courses start no earlier than 8am, and finish no later than 9pm?
- G12. Does the generated schedule indicate that there is at least a 10-minute rest period between any two classes?

Compiled texts:

- C1. The student is taking exactly 5 courses this semester.
- C2. The total units must be a minimum of 48 and a maximum of 54.
- C3. Each course has 6, 12, or 15 units.
- C4. A 6-unit course has 1 class per week.
- C5. A 12-unit course has 2 classes per week.
- C6. A 15-unit course has 2 classes and 1 recitation per week.
- C7. Each class lasts 1 hour and 20 minutes.
- C8. Each recitation lasts 45 minutes.
- C9. No course should be scheduled twice on the same day.
- C10. No courses should be scheduled between 12pm and 1pm.
- C11. No courses should be scheduled on Wednesday afternoons, Thursday afternoons, and Friday afternoons due to basketball training.
- C12. Courses should start no earlier than 8am.
- C13. Courses should finish no later than 9pm.
- C14. There must be a minimum of 10 minutes rest between any two classes.

## domain_oriented_task_8

Instruction:

```text
Create a sequence of flash fiction stories limited to 50 words, all of which center around different characters (at least seven), each with their own unique name. Each story should give a brief insight into the character's life while still subtly contributing to a unifying narrative or theme that ties all the stories together.
```

Gold requirements:

- G1. Does the generated text present a sequence of flash fiction stories?
- G2. Does each story in the generated text adhere to a 50-word limit?
- G3. Do all of the stories in the generated text center around different characters?
- G4. Are there at least seven stories in the generated text?
- G5. Does each character in the generated stories have a unique name?
- G6. Does each story provide a brief insight into the character's life?
- G7. Does each story subtly contribute to a unifying narrative or theme that ties all the stories together?

Compiled texts:

- C1. Each story must be limited to 50 words.
- C2. There must be at least seven stories, each centering around a different character.
- C3. Each character must have their own unique name.
- C4. Each story must give a brief insight into the character's life.
- C5. Each story must subtly contribute to a unifying narrative or theme that ties all the stories together.
- C6. The sequence contains at least seven flash fiction stories.
- C7. Every story is 50 words or fewer.
- C8. Each story centers around a different character with a unique name.
- C9. Each story provides a brief insight into its character's life.
- C10. All stories together form a unifying narrative or theme.

## domain_oriented_task_92

Instruction:

```text
Create a narrative-style biography for George Washington that is less than 500 words. The biography should focus on the influence of his relationship with either Martha Washington, Alexander Hamilton, or Thomas Jefferson on both his personal and professional life. Please structure the biography into three distinct sections: 'Childhood and Upbringing,' 'Revolutionary War Leadership,' and 'Presidency.' Make sure to use these exact phrases as headers to clearly divide the sections. Ensure all information presented is historically accurate.
```

Gold requirements:

- G1. Is the generated text a biography for George Washington?
- G2. Is the generated biography written in a narrative style?
- G3. Does the generated biography contain fewer than 500 words?
- G4. Does the biography specifically focus on the influence of George Washington's relationship with either Martha Washington, Alexander Hamilton, or Thomas Jefferson?
- G5. Does the biography examine the impact of this relationship on both Washington's personal and professional life?
- G6. Is the biography structured into three distinct sections: 'Childhood and Upbringing,' 'Revolutionary War Leadership,' and 'Presidency'?
- G7. Are the exact phrases ('Childhood and Upbringing,' 'Revolutionary War Leadership,' and 'Presidency') used as headers to clearly divide the biography into sections?
- G8. Is all the information presented in the biography historically accurate?

Compiled texts:

- C1. The biography must be less than 500 words.
- C2. The biography must focus on the influence of Washington's relationship with either Martha Washington, Alexander Hamilton, or Thomas Jefferson on both his personal and professional life.
- C3. The biography must be structured into three distinct sections with the exact headers: 'Childhood and Upbringing,' 'Revolutionary War Leadership,' and 'Presidency.'
- C4. All information presented must be historically accurate.
- C5. The biography must be written in a narrative style.
- C6. The biography is under 500 words.
- C7. The biography focuses on the influence of Washington's relationship with one of Martha Washington, Alexander Hamilton, or Thomas Jefferson on both his personal and professional life.
- C8. The biography contains exactly three sections with the exact headers 'Childhood and Upbringing,' 'Revolutionary War Leadership,' and 'Presidency.'
- C9. All information presented is historically accurate.
- C10. The biography is written in a narrative style.
