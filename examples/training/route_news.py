from transformers import AutoModelForCausalLM, AutoTokenizer

tokenizer = AutoTokenizer.from_pretrained("sft-model", local_files_only=True)
model = AutoModelForCausalLM.from_pretrained("sft-model", local_files_only=True).eval()
story = "The striker scored twice in the final as her team lifted the league trophy."
messages = [
    {
        "role": "user",
        "content": ("Choose one label: World, Sports, Business, or Sci/Tech. Reply with the label only.\n\n" + story),
    }
]
inputs = tokenizer.apply_chat_template(messages, add_generation_prompt=True, return_tensors="pt", return_dict=True)
output = model.generate(**inputs, do_sample=False, max_new_tokens=8)
print(tokenizer.decode(output[0, inputs.input_ids.size(1) :], skip_special_tokens=True).strip())
