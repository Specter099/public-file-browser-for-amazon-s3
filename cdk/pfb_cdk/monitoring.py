# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Cost and error alerts, created only when an alert email is given.

Anyone can download files and list the bucket without limit, so the realistic
incident for a public site is a bill. The budget reports that; the alarm reports
a site that has stopped working.
"""

from aws_cdk import (
    Aws,
    CfnCondition,
    CfnParameter,
    CfnResource,
    Duration,
    Fn,
)
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_cloudwatch_actions as cloudwatch_actions
from aws_cdk import aws_iam as iam
from aws_cdk import aws_sns as sns
from constructs import Construct


class Monitoring(Construct):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        unique: str,
        distribution: cloudfront.Distribution,
        alert_email: CfnParameter,
        monthly_budget: CfnParameter,
    ) -> None:
        super().__init__(scope, construct_id)

        email = alert_email.value_as_string
        self._create_budget(email, monthly_budget)
        self._create_error_alarm(unique, email, distribution)

        # The email is a deploy-time parameter, so "no email" can only be
        # expressed as a CloudFormation condition on every resource here.
        has_email = CfnCondition(
            self,
            "HasAlertEmail",
            expression=Fn.condition_not(Fn.condition_equals(email, "")),
        )
        for child in self.node.find_all():
            if isinstance(child, CfnResource):
                child.cfn_options.condition = has_email

    def _create_budget(self, email: str, monthly_budget: CfnParameter) -> None:
        def notify(kind: str, percent: int):
            return budgets.CfnBudget.NotificationWithSubscribersProperty(
                notification=budgets.CfnBudget.NotificationProperty(
                    comparison_operator="GREATER_THAN",
                    notification_type=kind,
                    threshold=percent,
                    threshold_type="PERCENTAGE",
                ),
                subscribers=[
                    budgets.CfnBudget.SubscriberProperty(
                        address=email, subscription_type="EMAIL"
                    )
                ],
            )

        budgets.CfnBudget(
            self,
            "MonthlyBudget",
            budget=budgets.CfnBudget.BudgetDataProperty(
                # No budget_name: changing the email or amount can make
                # CloudFormation replace the budget, which fails for fixed names.
                budget_type="COST",
                time_unit="MONTHLY",
                budget_limit=budgets.CfnBudget.SpendProperty(
                    amount=monthly_budget.value_as_number, unit="USD"
                ),
                # Account-wide for these two services: narrowing it to this
                # stack would need cost allocation tags, which have to be
                # activated by hand in the billing console first.
                cost_filters={
                    "Service": ["Amazon CloudFront", "Amazon Simple Storage Service"]
                },
            ),
            notifications_with_subscribers=[
                notify("ACTUAL", 80),
                notify("ACTUAL", 100),
                notify("FORECASTED", 100),
            ],
        )

    def _create_error_alarm(
        self, unique: str, email: str, distribution: cloudfront.Distribution
    ) -> None:
        topic = sns.Topic(
            self,
            "AlertTopic",
            topic_name=f"public-file-browser-alerts-{unique}",
            enforce_ssl=True,
        )
        # An explicit topic policy replaces the default one, so the alarm needs
        # its own permission to publish.
        topic.add_to_resource_policy(
            iam.PolicyStatement(
                sid="AllowAlarmsToPublish",
                principals=[iam.ServicePrincipal("cloudwatch.amazonaws.com")],
                actions=["sns:Publish"],
                resources=[topic.topic_arn],
                conditions={"StringEquals": {"aws:SourceAccount": Aws.ACCOUNT_ID}},
            )
        )
        sns.Subscription(
            self,
            "AlertSubscription",
            topic=topic,
            protocol=sns.SubscriptionProtocol.EMAIL,
            endpoint=email,
        )

        # Fifteen minutes in a row, because on a quiet site one failed request
        # is enough to push a single five-minute rate over the threshold.
        alarm = cloudwatch.Alarm(
            self,
            "ServerErrorAlarm",
            alarm_name=f"public-file-browser-5xx-{unique}",
            alarm_description=(
                "Over 5% of requests to the public file browser have failed with "
                "a server error for 15 minutes."
            ),
            metric=cloudwatch.Metric(
                namespace="AWS/CloudFront",
                metric_name="5xxErrorRate",
                dimensions_map={
                    "DistributionId": distribution.distribution_id,
                    "Region": "Global",
                },
                statistic="Average",
                period=Duration.minutes(5),
            ),
            threshold=5,
            comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_THRESHOLD,
            evaluation_periods=3,
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )
        action = cloudwatch_actions.SnsAction(topic)
        alarm.add_alarm_action(action)
        alarm.add_ok_action(action)
