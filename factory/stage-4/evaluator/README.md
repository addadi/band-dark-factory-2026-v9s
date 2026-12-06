# Stage 4 evaluator rows

2cbdb650dfdf85a3346b3996216e9e8dd8ec13d4 (main, optd candidate named, stage-4 base policy):

- rows/2cbdb650-base-held-full11.csv: base policy, make_day(11, stage=4, 5000/200/300), container. BROKEN on the first order: the service answers 422 validation_failed, "body has unknown field 'second_restaurant_id'". The simulator sends the stage-4 two-restaurant order field; this revision does not accept it yet (B1 not on main). No day value; the pair cannot be scored at this revision.
