# Host the server on AWS Lambda

This gives the MCP server a public `https://` address, so ChatGPT and other web apps can use it. Lambda runs only when someone asks for something, so there is no computer to keep on. These steps are for a Mac and take about 20 minutes the first time.

**Cost:** AWS lists 1 million requests and 400,000 GB-seconds of Lambda free each month. This server uses half a GB, so that is about 800,000 seconds of work, far more than a few families need. Storing the uploaded code should cost a few cents a month at most. Check [AWS's pricing page](https://aws.amazon.com/lambda/pricing/) for current numbers.

## 1. Make an AWS account and a spending alert

1. Sign up at https://aws.amazon.com. It asks for a card.
2. In the AWS console, search for **Budgets**, choose **Create budget**, and pick the **Zero spend budget** template with your email. AWS then emails you if anything starts to cost money. Do this before you deploy.

## 2. Install the AWS CLI

Download and open the Mac installer: https://awscli.amazonaws.com/AWSCLIV2.pkg

Then open **Terminal** and check both of these print a version:

```
aws --version
python3 --version
```

`aws` must be 2.32 or newer. If `python3` is missing, macOS offers to install it; say yes.

## 3. Sign in

```
aws configure set region us-east-1
aws login
```

A browser window opens; sign in with your AWS account. Use another region if you like, but always the same one. If your account uses IAM Identity Center, use `aws sso login` instead.

## 4. Deploy

From the repo folder:

```
./mcp-server/lambda/deploy.sh
```

It builds the server, uploads it, checks that it answers, and prints your address:

```
Your server is live. Add this address to your AI app:
  https://abc123.lambda-url.us-east-1.on.aws/mcp
```

## 5. Add it to ChatGPT

In ChatGPT on the web, open the settings for apps or connectors, turn on **Developer mode** if it asks, and add a custom MCP server:

- **Name:** Family meal prep
- **URL:** the address from step 4, including `/mcp`
- **Authentication:** none

Then start a chat with it turned on and say "plan my family's meals this week".

The menu names and which plans allow this change often, so follow [OpenAI's help page](https://help.openai.com/en/articles/12584461-developer-mode-and-full-mcp-connectors-in-chatgpt) if yours looks different.

## Update or remove it

- **After changing recipes or code:** `aws login`, then `./mcp-server/lambda/deploy.sh` again. The address stays the same.
- **To take it down:** `./mcp-server/lambda/deploy.sh remove`. This deletes the server, its address and the uploaded code.

## Who can use it, and what it keeps

- There is no login. Anyone who has the address can use it, and their use counts towards your bill, so share it only with people you trust.
- It handles at most 5 requests at a time, or your account's own limit if that is low, as it is for new accounts. That slows down misuse, but it isn't a spending limit; the budget alert is what tells you.
- It saves nothing about families. Their answers pass through it, but aren't written to its logs. Logs hold only start and stop times and errors, for 14 days.
- People can't add recipes through it. That works only on their own computer.

## Problems

| You see | Do this |
| --- | --- |
| `Not signed in to AWS` | Run `aws login` again; sign-ins run out. |
| `aws: error: argument command: Invalid choice` for `login` | Your AWS CLI is too old. Install it again from step 2. |
| `AccessDenied` while deploying | Your AWS user can't create Lambda functions, roles or buckets. Sign in as the account owner or an administrator. |
| `ROLLBACK_COMPLETE` | The first try failed. Run `./mcp-server/lambda/deploy.sh remove`, then deploy again. |
| `did not answer` | Wait a minute and run the script again. If it still fails, look in the AWS console under **CloudFormation > family-mealprep > Events**. |
| The first answer is slow | Normal: Lambda takes a few seconds to wake up after a quiet spell. |
